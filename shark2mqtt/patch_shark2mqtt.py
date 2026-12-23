from pathlib import Path

# Locate the upstream Shark2MQTT source files.
main_path = Path("/app/src/main.py")
mqtt_path = Path("/app/src/mqtt_client.py")

main_source = main_path.read_text(encoding="utf-8")
mqtt_source = mqtt_path.read_text(encoding="utf-8")

# ---------------------------------------------------------
# FIX 1: Prefer the current Skegox room list when its floor
# ID differs from an older Ayla MARD map.
# ---------------------------------------------------------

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

    # Prefer the current Skegox room list when its floor ID
    # differs from an older, potentially stale Ayla MARD map.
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

if main_source.count(old_rooms) != 1:
    raise SystemExit("ERROR: Room-selection code was not found exactly once.")

main_source = main_source.replace(old_rooms, new_rooms, 1)

# ---------------------------------------------------------
# FIX 2: Select the floor plan from the same source that
# supplied the room list. Clear stale map and room entries
# when the current Skegox room list wins.
# ---------------------------------------------------------

old_map = '''    await _publish_floor_plan(
        mqtt, config, device,
        skegox_mard if skegox_mard.rooms else ayla, rendered_maps,
    )
'''

new_map = '''    # A migrated robot with a changed floor ID must not retain
    # the old Ayla room buttons or old Ayla floor-plan image.
    if (
        first_poll
        and choice is not None
        and choice[0] == "Skegox Robot_Room_List (floor ID differs from Ayla MARD)"
    ):
        if ayla is not None and ayla.rooms:
            await mqtt.clear_stale_room_buttons(device, ayla.rooms)
        await mqtt.clear_floor_plan(device)

    # Publish only the floor plan belonging to the selected room source.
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

if main_source.count(old_map) != 1:
    raise SystemExit("ERROR: Floor-plan code was not found exactly once.")

main_source = main_source.replace(old_map, new_map, 1)

# ---------------------------------------------------------
# FIX 3: Add explicit cleanup methods to the MQTT client.
# These remove retained discovery configurations and images.
# ---------------------------------------------------------

marker = '''    async def publish_discovery(self, device: SharkVacuum) -> None:
'''

methods = '''    async def clear_stale_room_buttons(
        self, device: SharkVacuum, obsolete_rooms: list[str],
    ) -> None:
        """Remove retained HA room-button configurations from an old map."""
        dsn = device.dsn
        uid = f"shark2mqtt_{dsn}"
        current_slugs = self._published_rooms.get(dsn, set())
        taken: set[str] = set()

        for room in obsolete_rooms:
            room_slug = room_id_slug(room, taken)
            taken.add(room_slug)

            if room_slug in current_slugs:
                continue

            await self._publish(
                f"{HA_DISCOVERY_PREFIX}/button/{uid}_clean_{room_slug}/config",
                "",
                retain=True,
            )
            logger.info(
                "Removed obsolete room button %s for %s",
                room, device.product_name,
            )

    async def clear_floor_plan(self, device: SharkVacuum) -> None:
        """Remove an obsolete retained floor-plan image and its discovery."""
        dsn = device.dsn
        uid = f"shark2mqtt_{dsn}"

        await self._publish(
            f"{HA_DISCOVERY_PREFIX}/image/{uid}_map/config",
            "",
            retain=True,
        )
        await self._publish(
            f"{self._prefix}/{dsn}/map",
            "",
            retain=True,
        )

        self._map_sigs.pop(dsn, None)

        logger.info(
            "Removed obsolete floor plan for %s",
            device.product_name,
        )

'''

if mqtt_source.count(marker) != 1:
    raise SystemExit("ERROR: MQTT discovery insertion point was not found exactly once.")

mqtt_source = mqtt_source.replace(marker, methods + marker, 1)

# ---------------------------------------------------------
# Validate BOTH modified Python modules before writing.
# ---------------------------------------------------------

compile(main_source, str(main_path), "exec")
compile(mqtt_source, str(mqtt_path), "exec")

main_path.write_text(main_source, encoding="utf-8")
mqtt_path.write_text(mqtt_source, encoding="utf-8")

print("SUCCESS: Wall-E room-selection and MQTT cleanup patches applied.")
