from pathlib import Path

main_file = Path("/app/src/main.py")
source = main_file.read_text(encoding="utf-8")

# Fix 1: Prefer the current Skegox room list when its floor ID
# conflicts with an older Ayla MARD map.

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
    # Prefer the current Skegox shadow list when its floor ID differs
    # from the older Ayla MARD map on a migrated account.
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

if source.count(old_rooms) != 1:
    raise SystemExit("ERROR: Could not find the expected room-selection code exactly once.")

source = source.replace(old_rooms, new_rooms, 1)

# Fix 2: Only publish a floor plan from the MARD that supplied
# the selected room list. Never publish a stale Ayla map as current.

old_map = '''    await _publish_floor_plan(
        mqtt, config, device,
        skegox_mard if skegox_mard.rooms else ayla, rendered_maps,
    )
'''

new_map = '''    # Only publish a floor plan from the MARD source that won selection.
    # A Skegox Robot_Room_List has no room geometry, so do not publish
    # an obsolete Ayla floor plan when the current Skegox list wins.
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

if source.count(old_map) != 1:
    raise SystemExit("ERROR: Could not find the expected floor-plan code exactly once.")

source = source.replace(old_map, new_map, 1)

# Validate Python syntax before replacing the original file.
compile(source, str(main_file), "exec")

main_file.write_text(source, encoding="utf-8")

print("SUCCESS: Shark2MQTT Wall-E room-selection patch applied.")
