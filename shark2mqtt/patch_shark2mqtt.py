from pathlib import Path


def replace_once(source, old, new, label):
    count = source.count(old)
    if count != 1:
        raise SystemExit(
            f"ERROR: Expected one occurrence of {label}, found {count}."
        )
    return source.replace(old, new, 1)


main_path = Path("/app/src/main.py")
mqtt_path = Path("/app/src/mqtt_client.py")

main_source = main_path.read_text(encoding="utf-8")
mqtt_source = mqtt_path.read_text(encoding="utf-8")


# =========================================================
# FIX 1: Prefer the current Skegox room list when its floor
# ID differs from an older Ayla MARD map.
# =========================================================

old_rooms = '''    if skegox_mard.rooms:
        return "Skegox MARD", skegox_mard.rooms, skegox_mard.name_map, skegox_mard.floor_id
    if ayla_mard and ayla_mard.rooms:
        return "Ayla MARD", ayla_mard.rooms, ayla_mard.name_map, ayla_mard.floor_id
    if not device.rooms and ayla_room_list is not None:
        floor_id, rooms = ayla_room_list
        return "Ayla Robot_Room_List fallback", rooms, None, floor_id
    return None
'''

new_rooms = '''    if skegox_mard.rooms:
        return "Skegox MARD", skegox_mard.rooms, skegox_mard.name_map, skegox_mard.floor_id

    # Migrated robots can have an obsolete Ayla map.
    # If the current Skegox room list has a different floor ID,
    # prefer that current list.
    if (
        device.rooms
        and device.floor_id
        and ayla_mard
        and ayla_mard.rooms
        and ayla_mard.floor_id
        and device.floor_id != ayla_mard.floor_id
    ):
        return (
            "Skegox Robot_Room_List (floor ID differs from Ayla MARD)",
            device.rooms,
            None,
            device.floor_id,
        )

    if ayla_mard and ayla_mard.rooms:
        return "Ayla MARD", ayla_mard.rooms, ayla_mard.name_map, ayla_mard.floor_id
    if not device.rooms and ayla_room_list is not None:
        floor_id, rooms = ayla_room_list
        return "Ayla Robot_Room_List fallback", rooms, None, floor_id
    return None
'''

main_source = replace_once(
    main_source, old_rooms, new_rooms, "room selection"
)


# =========================================================
# FIX 2: Use the same MARD source for the floor plan that
# supplied the selected room list.
# Clear the stale Ayla floor plan when Skegox's current
# Robot_Room_List wins.
# =========================================================

# Seed stale room buttons BEFORE Home Assistant discovery runs.
old_discovery = '''    devices_map[device.dsn] = device
    await mqtt.publish_discovery(device)
'''

new_discovery = '''    devices_map[device.dsn] = device

    # Seed the old Ayla room slugs before normal discovery
    # calculates and deletes obsolete retained MQTT buttons.
    if (
        choice is not None
        and choice[0] == "Skegox Robot_Room_List (floor ID differs from Ayla MARD)"
    ):
        if ayla is not None and ayla.rooms:
            mqtt.seed_stale_room_buttons(device, ayla.rooms)

    await mqtt.publish_discovery(device)
'''

main_source = replace_once(
    main_source, old_discovery, new_discovery, "pre-discovery room cleanup"
)

old_map = '''    # Floor plan from whichever MARD supplied the rooms.
    await _publish_floor_plan(
        mqtt, config, device,
        skegox_mard if skegox_mard.rooms else ayla, rendered_maps,
    )
'''

new_map = '''    # When the current Skegox room list wins over a stale Ayla
    # map, seed cleanup for old room buttons and remove the
    # obsolete retained floor-plan image.
    if (
        choice is not None
        and choice[0] == "Skegox Robot_Room_List (floor ID differs from Ayla MARD)"
    ):
        await mqtt.clear_map(device)

    # Only render a floor plan from the MARD that supplied the
    # selected room list. A Robot_Room_List has no map geometry.
    selected_mard = None
    if choice is not None:
        if choice[0] == "Skegox MARD":
            selected_mard = skegox_mard
        elif choice[0] == "Ayla MARD":
            selected_mard = ayla

    await _publish_floor_plan(
        mqtt, config, device, selected_mard, rendered_maps,
    )
'''

main_source = replace_once(
    main_source, old_map, new_map, "floor-plan selection"
)


# =========================================================
# FIX 3: Track stale room cleanup across application
# restarts. The existing MQTT discovery cleanup will remove
# these old retained buttons when current discovery runs.
# =========================================================

old_published_rooms = '''        self._published_rooms: dict[str, set[str]] = {}  # device_id -> room slugs
'''

new_published_rooms = '''        self._published_rooms: dict[str, set[str]] = {}  # device_id -> room slugs
        self._seeded_stale_rooms: set[str] = set()
'''

mqtt_source = replace_once(
    mqtt_source,
    old_published_rooms,
    new_published_rooms,
    "published room tracking",
)


# =========================================================
# FIX 4: Add two MQTT helper methods:
# - Seed old room-button slugs so existing cleanup removes them.
# - Delete a stale retained floor-plan image and discovery.
# =========================================================

marker = '''    async def publish_discovery(self, device: SharkVacuum) -> None:
'''

methods = '''    def seed_stale_room_buttons(
        self, device: SharkVacuum, rooms: list[str],
    ) -> None:
        """Remember old room buttons so normal discovery removes them."""
        dsn = device.dsn

        if dsn in self._seeded_stale_rooms:
            return

        previous = self._published_rooms.setdefault(dsn, set())
        taken: set[str] = set()

        for room in rooms:
            slug = room_id_slug(room, taken)
            taken.add(slug)
            previous.add(slug)

        self._seeded_stale_rooms.add(dsn)

        logger.info(
            "Prepared stale room-button cleanup for %s: %s",
            device.product_name,
            sorted(previous),
        )

    async def clear_map(self, device: SharkVacuum) -> None:
        """Delete an obsolete retained floor-plan image from HA and MQTT."""
        dsn = device.dsn

        # Avoid repeatedly clearing the same map on every poll.
        if self._map_sigs.get(dsn) == "__cleared__":
            return

        uid = f"shark2mqtt_{dsn}"
        topic = f"{self._prefix}/{dsn}/map"

        await self._publish(
            f"{HA_DISCOVERY_PREFIX}/image/{uid}_map/config",
            "",
            retain=True,
        )

        await self._publish(topic, "", retain=True)

        self._map_sigs[dsn] = "__cleared__"

        logger.info(
            "Removed obsolete floor plan for %s (%s)",
            device.product_name,
            dsn,
        )

'''

mqtt_source = replace_once(
    mqtt_source,
    marker,
    methods + marker,
    "MQTT discovery insertion point",
)


# =========================================================
# Validate both files before changing either one.
# =========================================================

compile(main_source, str(main_path), "exec")
compile(mqtt_source, str(mqtt_path), "exec")

main_path.write_text(main_source, encoding="utf-8")
mqtt_path.write_text(mqtt_source, encoding="utf-8")

print("SUCCESS: Wall-E room-selection patch applied.")
print("SUCCESS: Obsolete room-button cleanup prepared.")
print("SUCCESS: Obsolete floor-plan cleanup prepared.")
print("SUCCESS: Both modified Python files passed syntax checks.")
