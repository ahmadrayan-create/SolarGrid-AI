from collections import defaultdict


def evaluate_schedule_energy(schedule, config, solar_by_hour, outages_by_feeder):
    rooms_map = {r["id"]: r for r in config["rooms"]}
    courses_map = {c["id"]: c for c in config["courses"]}
    tariffs = config["tariffs"]
    gen_cap = float(config["generator_capacity_kw"])

    slot_assignments = defaultdict(list)
    for item in schedule:
        slot_assignments[item["slot_index"]].append(item)

    hourly_breakdown = []
    assignment_power_source = {}

    total_load_kwh = 0.0
    total_solar_used_kwh = 0.0
    total_wapda_kwh = 0.0
    total_gen_kwh = 0.0
    total_unmet_kwh = 0.0
    total_cost_pkr = 0.0
    total_diesel_liters = 0.0

    for slot_info in config["time_slots"]:
        s_idx = slot_info["index"]
        hour = slot_info["hour"]
        avail_solar = float(solar_by_hour.get(hour, 0.0))

        items = slot_assignments.get(s_idx, [])
        f1_out = hour in outages_by_feeder.get("F1", [])
        f2_out = hour in outages_by_feeder.get("F2", [])

        slot_load = 0.0
        outage_load_gen = 0.0
        outage_load_nogen = 0.0
        grid_ok_load = 0.0

        for it in items:
            room = rooms_map[it["room_id"]]
            course = courses_map[it["course_id"]]
            load = max(float(room["load_kw"]), float(course["base_load_kw"]))
            slot_load += load

            is_out = (room["feeder"] == "F1" and f1_out) or (room["feeder"] == "F2" and f2_out)
            if is_out:
                if room["has_generator"]:
                    outage_load_gen += load
                else:
                    outage_load_nogen += load
            else:
                grid_ok_load += load

        remaining_solar = avail_solar

        solar_to_nogen = min(remaining_solar, outage_load_nogen)
        remaining_solar -= solar_to_nogen
        unmet_nogen = max(0.0, outage_load_nogen - solar_to_nogen)

        solar_to_outgen = min(remaining_solar, outage_load_gen)
        remaining_solar -= solar_to_outgen
        rem_outgen = max(0.0, outage_load_gen - solar_to_outgen)

        gen_used = min(gen_cap, rem_outgen)
        unmet_gen = max(0.0, rem_outgen - gen_used)

        solar_to_grid = min(remaining_solar, grid_ok_load)
        remaining_solar -= solar_to_grid
        wapda_used = max(0.0, grid_ok_load - solar_to_grid)

        solar_used = solar_to_nogen + solar_to_outgen + solar_to_grid
        unmet = unmet_nogen + unmet_gen

        wapda_rate = tariffs["wapda_peak_pkr"] if hour in tariffs["peak_hours"] else tariffs["wapda_normal_pkr"]
        wapda_cost = wapda_used * wapda_rate
        diesel_cost = gen_used * tariffs["diesel_pkr_per_kwh"]
        diesel_liters = gen_used * tariffs["diesel_liters_per_kwh"]
        hour_cost = wapda_cost + diesel_cost

        total_load_kwh += slot_load
        total_solar_used_kwh += solar_used
        total_wapda_kwh += wapda_used
        total_gen_kwh += gen_used
        total_unmet_kwh += unmet
        total_cost_pkr += hour_cost
        total_diesel_liters += diesel_liters

        for it in items:
            room = rooms_map[it["room_id"]]
            is_out = (room["feeder"] == "F1" and f1_out) or (room["feeder"] == "F2" and f2_out)
            if is_out:
                if unmet > 0.1 and not room["has_generator"]:
                    src = "UNPOWERED"
                elif gen_used > 0.1 and solar_used > 0.1:
                    src = "GENERATOR" if gen_used >= solar_to_outgen else "HYBRID"
                elif gen_used > 0.1:
                    src = "GENERATOR"
                else:
                    src = "SOLAR"
            else:
                if wapda_used <= 0.1:
                    src = "SOLAR"
                elif solar_to_grid > 0.1:
                    src = "HYBRID"
                else:
                    src = "WAPDA"
            assignment_power_source[it["course_id"]] = src

        hourly_breakdown.append({
            "slot_index": s_idx,
            "hour": hour,
            "label": slot_info["label"],
            "solar_available_kw": round(avail_solar, 2),
            "campus_load_kw": round(slot_load, 2),
            "solar_used_kw": round(solar_used, 2),
            "wapda_used_kw": round(wapda_used, 2),
            "generator_used_kw": round(gen_used, 2),
            "unmet_load_kw": round(unmet, 2),
            "cost_pkr": round(hour_cost, 1),
            "f1_outage": f1_out,
            "f2_outage": f2_out,
        })

    batch_slots = defaultdict(list)
    for it in schedule:
        course = courses_map[it["course_id"]]
        batch_slots[course["batch"]].append(it["slot_index"])

    total_idle_gaps = 0
    for slots in batch_slots.values():
        if len(slots) > 1:
            unique_sorted = sorted(set(slots))
            span = unique_sorted[-1] - unique_sorted[0] + 1
            total_idle_gaps += max(0, span - len(unique_sorted))

    solar_pct = (total_solar_used_kwh / total_load_kwh * 100.0) if total_load_kwh > 0 else 0.0

    return {
        "total_load_kwh": round(total_load_kwh, 2),
        "solar_used_kwh": round(total_solar_used_kwh, 2),
        "wapda_used_kwh": round(total_wapda_kwh, 2),
        "generator_used_kwh": round(total_gen_kwh, 2),
        "unmet_load_kwh": round(total_unmet_kwh, 2),
        "solar_utilization_pct": round(solar_pct, 1),
        "total_cost_pkr": round(total_cost_pkr, 1),
        "diesel_liters": round(total_diesel_liters, 2),
        "student_idle_gaps": int(total_idle_gaps),
        "hourly_breakdown": hourly_breakdown,
        "assignment_power_source": assignment_power_source,
    }
