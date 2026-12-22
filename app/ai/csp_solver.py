import random
from collections import defaultdict


def check_hard_constraints(
    schedule,
    config,
    solar_by_hour,
    outages_by_feeder,
    unavailable_instructors=None,
):
    if unavailable_instructors is None:
        unavailable_instructors = {}

    rooms_map = {r["id"]: r for r in config["rooms"]}
    courses_map = {c["id"]: c for c in config["courses"]}
    slots_map = {s["index"]: s["hour"] for s in config["time_slots"]}
    gen_cap = float(config["generator_capacity_kw"])

    violations = []
    seen_room = set()
    seen_instructor = set()
    seen_batch = set()
    slot_items = defaultdict(list)

    for item in schedule:
        cid = item["course_id"]
        s_idx = item["slot_index"]
        rid = item["room_id"]
        course = courses_map[cid]
        room = rooms_map[rid]
        hour = slots_map[s_idx]

        if room["type"] != course["type"]:
            violations.append(f"Room type mismatch for {cid} in {rid}")

        if (s_idx, rid) in seen_room:
            violations.append(f"Room clash in {rid} at slot {s_idx}")
        seen_room.add((s_idx, rid))

        if (s_idx, course["instructor"]) in seen_instructor:
            violations.append(f"Instructor clash for {course['instructor']} at slot {s_idx}")
        seen_instructor.add((s_idx, course["instructor"]))

        if (s_idx, course["batch"]) in seen_batch:
            violations.append(f"Batch clash for {course['batch']} at slot {s_idx}")
        seen_batch.add((s_idx, course["batch"]))

        blocked_hours = unavailable_instructors.get(course["instructor"], [])
        if hour in blocked_hours:
            violations.append(f"Instructor {course['instructor']} unavailable at hour {hour}")

        slot_items[s_idx].append((course, room))

    for s_idx, pairs in slot_items.items():
        hour = slots_map[s_idx]
        avail_solar = float(solar_by_hour.get(hour, 0.0))
        f1_out = hour in outages_by_feeder.get("F1", [])
        f2_out = hour in outages_by_feeder.get("F2", [])

        out_nogen = 0.0
        out_gen = 0.0
        for course, room in pairs:
            load = max(float(room["load_kw"]), float(course["base_load_kw"]))
            is_out = (room["feeder"] == "F1" and f1_out) or (room["feeder"] == "F2" and f2_out)
            if is_out:
                if room["has_generator"]:
                    out_gen += load
                else:
                    out_nogen += load

        if out_nogen > avail_solar + 0.01:
            violations.append(f"Non-generator rooms exceed solar capacity at hour {hour}")
        rem_solar = max(0.0, avail_solar - out_nogen)
        if out_gen > rem_solar + gen_cap + 0.01:
            violations.append(f"Total outage load exceeds solar + generator capacity at hour {hour}")

    return len(violations), violations


class CSPScheduler:
    def __init__(self, config, solar_by_hour, outages_by_feeder, unavailable_instructors=None):
        self.config = config
        self.solar_by_hour = solar_by_hour
        self.outages_by_feeder = outages_by_feeder
        self.unavailable_instructors = unavailable_instructors or {}
        self.rooms_map = {r["id"]: r for r in config["rooms"]}
        self.courses_map = {c["id"]: c for c in config["courses"]}
        self.slots = config["time_slots"]
        self.gen_cap = float(config["generator_capacity_kw"])

    def _build_domains(self):
        domains = {}
        for c in self.config["courses"]:
            valid_rooms = [r for r in self.config["rooms"] if r["type"] == c["type"]]
            blocked_hours = set(self.unavailable_instructors.get(c["instructor"], []))
            dom = []
            for s in self.slots:
                if s["hour"] in blocked_hours:
                    continue
                for r in valid_rooms:
                    dom.append((s["index"], r["id"]))
            domains[c["id"]] = dom
        return domains

    def _is_consistent(self, cid, slot_idx, room_id, assignment, slot_loads_outage):
        course = self.courses_map[cid]
        room = self.rooms_map[room_id]
        hour = self.slots[slot_idx]["hour"]

        for other_cid, (o_slot, o_room) in assignment.items():
            if o_slot != slot_idx:
                continue
            if o_room == room_id:
                return False
            other_course = self.courses_map[other_cid]
            if other_course["instructor"] == course["instructor"]:
                return False
            if other_course["batch"] == course["batch"]:
                return False

        is_out = hour in self.outages_by_feeder.get(room["feeder"], [])
        if is_out:
            load = max(float(room["load_kw"]), float(course["base_load_kw"]))
            avail_solar = float(self.solar_by_hour.get(hour, 0.0))
            curr_nogen, curr_gen = slot_loads_outage[slot_idx]
            new_nogen = curr_nogen + (0.0 if room["has_generator"] else load)
            new_gen = curr_gen + (load if room["has_generator"] else 0.0)

            if new_nogen > avail_solar + 0.01:
                return False
            rem_solar = max(0.0, avail_solar - new_nogen)
            if new_gen > rem_solar + self.gen_cap + 0.01:
                return False

        return True

    def solve(self, rng=None, prefer_solar_bias=False):
        if rng is None:
            rng = random.Random()

        domains = self._build_domains()
        course_ids = list(domains.keys())
        assignment = {}
        slot_loads_outage = {s["index"]: [0.0, 0.0] for s in self.slots}

        def pick_next_var():
            unassigned = [cid for cid in course_ids if cid not in assignment]
            if not unassigned:
                return None
            return min(
                unassigned,
                key=lambda cid: (
                    len(domains[cid]),
                    0 if self.courses_map[cid]["type"] == "lab" else 1,
                    rng.random(),
                ),
            )

        steps = {"count": 0}

        def backtrack():
            if len(assignment) == len(course_ids):
                return True
            if steps["count"] > 4000:
                return False
            steps["count"] += 1

            cid = pick_next_var()
            candidates = list(domains[cid])
            if prefer_solar_bias and self.courses_map[cid]["type"] == "lab":
                candidates.sort(
                    key=lambda pair: (
                        -float(self.solar_by_hour.get(self.slots[pair[0]]["hour"], 0.0)),
                        rng.random() * 5.0,
                    )
                )
            else:
                rng.shuffle(candidates)

            course = self.courses_map[cid]
            for s_idx, rid in candidates:
                if self._is_consistent(cid, s_idx, rid, assignment, slot_loads_outage):
                    assignment[cid] = (s_idx, rid)
                    room = self.rooms_map[rid]
                    hour = self.slots[s_idx]["hour"]
                    is_out = hour in self.outages_by_feeder.get(room["feeder"], [])
                    load = max(float(room["load_kw"]), float(course["base_load_kw"]))

                    if is_out:
                        if room["has_generator"]:
                            slot_loads_outage[s_idx][1] += load
                        else:
                            slot_loads_outage[s_idx][0] += load

                    if backtrack():
                        return True

                    del assignment[cid]
                    if is_out:
                        if room["has_generator"]:
                            slot_loads_outage[s_idx][1] -= load
                        else:
                            slot_loads_outage[s_idx][0] -= load
            return False

        if not backtrack():
            return self._fallback_greedy(domains, rng)

        return [
            {"course_id": cid, "slot_index": assignment[cid][0], "room_id": assignment[cid][1]}
            for cid in course_ids
        ]

    def _fallback_greedy(self, domains, rng):
        assignment = {}
        slot_loads_outage = {s["index"]: [0.0, 0.0] for s in self.slots}
        for cid, dom in domains.items():
            course = self.courses_map[cid]
            opts = list(dom)
            rng.shuffle(opts)
            for s_idx, rid in opts:
                if self._is_consistent(cid, s_idx, rid, assignment, slot_loads_outage):
                    assignment[cid] = (s_idx, rid)
                    room = self.rooms_map[rid]
                    hour = self.slots[s_idx]["hour"]
                    if hour in self.outages_by_feeder.get(room["feeder"], []):
                        load = max(float(room["load_kw"]), float(course["base_load_kw"]))
                        load_index = 1 if room["has_generator"] else 0
                        slot_loads_outage[s_idx][load_index] += load
                    break
            else:
                raise RuntimeError(f"No feasible fallback placement exists for course {cid}")

        return [
            {"course_id": cid, "slot_index": assignment[cid][0], "room_id": assignment[cid][1]}
            for cid in domains
        ]


def build_naive_static_baseline(config, solar_by_hour, outages_by_feeder, unavailable_instructors=None):
    unavail = unavailable_instructors or {}
    rooms_by_type = defaultdict(list)
    for r in config["rooms"]:
        rooms_by_type[r["type"]].append(r)

    naive_slot_order = [0, 7, 1, 6, 2, 5, 3, 4]
    used_room = set()
    used_inst = set()
    used_batch = set()
    schedule = []

    for c in config["courses"]:
        blocked = set(unavail.get(c["instructor"], []))
        placed = False
        for s_idx in naive_slot_order:
            hour = config["time_slots"][s_idx]["hour"]
            if hour in blocked:
                continue
            for r in rooms_by_type[c["type"]]:
                if (
                    (s_idx, r["id"]) not in used_room
                    and (s_idx, c["instructor"]) not in used_inst
                    and (s_idx, c["batch"]) not in used_batch
                ):
                    schedule.append({"course_id": c["id"], "slot_index": s_idx, "room_id": r["id"]})
                    used_room.add((s_idx, r["id"]))
                    used_inst.add((s_idx, c["instructor"]))
                    used_batch.add((s_idx, c["batch"]))
                    placed = True
                    break
            if placed:
                break

        if not placed:
            r = rooms_by_type[c["type"]][0]
            schedule.append({"course_id": c["id"], "slot_index": 0, "room_id": r["id"]})

    return schedule
