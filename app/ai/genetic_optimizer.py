import copy
import random
from app.ai.csp_solver import CSPScheduler, check_hard_constraints, build_naive_static_baseline
from app.ai.energy_calculator import evaluate_schedule_energy


class GeneticScheduler:
    def __init__(
        self,
        config,
        solar_by_hour,
        outages_by_feeder,
        unavailable_instructors=None,
        population_size=44,
        generations=110,
        mutation_rate=0.22,
        seed=42,
    ):
        self.config = config
        self.solar_by_hour = solar_by_hour
        self.outages_by_feeder = outages_by_feeder
        self.unavailable_instructors = unavailable_instructors or {}
        self.population_size = population_size
        self.generations = generations
        self.mutation_rate = mutation_rate
        self.rng = random.Random(seed)

        self.rooms_by_type = {"lab": [], "classroom": []}
        for r in config["rooms"]:
            self.rooms_by_type[r["type"]].append(r["id"])

        self.courses_map = {c["id"]: c for c in config["courses"]}
        self.slots_count = len(config["time_slots"])

    def fitness(self, chromosome):
        n_violations, _ = check_hard_constraints(
            chromosome,
            self.config,
            self.solar_by_hour,
            self.outages_by_feeder,
            self.unavailable_instructors,
        )
        energy = evaluate_schedule_energy(
            chromosome,
            self.config,
            self.solar_by_hour,
            self.outages_by_feeder,
        )

        score = 1000.0
        score += 4.2 * energy["solar_utilization_pct"]
        score -= 0.085 * energy["total_cost_pkr"]
        score -= 22.0 * energy["generator_used_kwh"]
        score -= 7.5 * energy["student_idle_gaps"]
        score -= 150.0 * energy["unmet_load_kwh"]
        score -= 550.0 * n_violations

        return round(score, 2), n_violations, energy

    def _repair_conflicts(self, chromosome):
        repaired = copy.deepcopy(chromosome)
        used_room = set()
        used_inst = set()
        used_batch = set()

        for gene in repaired:
            course = self.courses_map[gene["course_id"]]
            s_idx = gene["slot_index"]
            rid = gene["room_id"]
            hour = self.config["time_slots"][s_idx]["hour"]
            blocked = set(self.unavailable_instructors.get(course["instructor"], []))

            clash = (
                (s_idx, rid) in used_room
                or (s_idx, course["instructor"]) in used_inst
                or (s_idx, course["batch"]) in used_batch
                or hour in blocked
            )

            if clash:
                candidate_slots = list(range(self.slots_count))
                self.rng.shuffle(candidate_slots)
                candidate_rooms = list(self.rooms_by_type[course["type"]])
                self.rng.shuffle(candidate_rooms)

                fixed = False
                for ns in candidate_slots:
                    nhour = self.config["time_slots"][ns]["hour"]
                    if nhour in blocked:
                        continue
                    for nr in candidate_rooms:
                        if (
                            (ns, nr) not in used_room
                            and (ns, course["instructor"]) not in used_inst
                            and (ns, course["batch"]) not in used_batch
                        ):
                            gene["slot_index"] = ns
                            gene["room_id"] = nr
                            s_idx, rid = ns, nr
                            fixed = True
                            break
                    if fixed:
                        break

            used_room.add((s_idx, rid))
            used_inst.add((s_idx, course["instructor"]))
            used_batch.add((s_idx, course["batch"]))

        return repaired

    def _tournament_select(self, scored_pop, k=3):
        sample = self.rng.sample(scored_pop, min(k, len(scored_pop)))
        sample.sort(key=lambda x: x[0], reverse=True)
        return sample[0][1]

    def _crossover(self, parent_a, parent_b):
        cut = self.rng.randint(1, len(parent_a) - 1)
        child = copy.deepcopy(parent_a[:cut]) + copy.deepcopy(parent_b[cut:])
        return self._repair_conflicts(child)

    def _mutate(self, chromosome):
        mutant = copy.deepcopy(chromosome)
        if self.rng.random() > self.mutation_rate:
            return mutant

        if self.rng.random() < 0.45:
            idx1, idx2 = self.rng.sample(range(len(mutant)), 2)
            c1 = self.courses_map[mutant[idx1]["course_id"]]
            c2 = self.courses_map[mutant[idx2]["course_id"]]
            if c1["type"] == c2["type"]:
                mutant[idx1]["slot_index"], mutant[idx2]["slot_index"] = (
                    mutant[idx2]["slot_index"],
                    mutant[idx1]["slot_index"],
                )
        else:
            num_changes = self.rng.choice([1, 2])
            for _ in range(num_changes):
                idx = self.rng.randrange(len(mutant))
                course = self.courses_map[mutant[idx]["course_id"]]
                blocked = set(self.unavailable_instructors.get(course["instructor"], []))
                valid_slots = [
                    s["index"]
                    for s in self.config["time_slots"]
                    if s["hour"] not in blocked
                ]
                if valid_slots:
                    if course["type"] == "lab" and self.rng.random() < 0.6:
                        weights = [
                            max(1.0, float(self.solar_by_hour.get(self.config["time_slots"][si]["hour"], 1.0)))
                            for si in valid_slots
                        ]
                        mutant[idx]["slot_index"] = self.rng.choices(valid_slots, weights=weights, k=1)[0]
                    else:
                        mutant[idx]["slot_index"] = self.rng.choice(valid_slots)
                mutant[idx]["room_id"] = self.rng.choice(self.rooms_by_type[course["type"]])

        return self._repair_conflicts(mutant)

    def optimize(self):
        csp = CSPScheduler(
            self.config,
            self.solar_by_hour,
            self.outages_by_feeder,
            self.unavailable_instructors,
        )

        baseline_schedule = build_naive_static_baseline(
            self.config,
            self.solar_by_hour,
            self.outages_by_feeder,
            self.unavailable_instructors,
        )
        baseline_fit, baseline_viol, baseline_energy = self.fitness(baseline_schedule)

        population = []
        for i in range(self.population_size):
            bias = (i < self.population_size // 4)
            chrom = csp.solve(rng=self.rng, prefer_solar_bias=bias)
            population.append(chrom)

        history = []
        best_overall = None

        for gen in range(1, self.generations + 1):
            scored = []
            for chrom in population:
                fit, viol, energy = self.fitness(chrom)
                scored.append((fit, chrom, viol, energy))

            scored.sort(key=lambda x: x[0], reverse=True)
            best_gen = scored[0]
            avg_fit = sum(x[0] for x in scored) / len(scored)

            if best_overall is None or best_gen[0] > best_overall[0]:
                best_overall = copy.deepcopy(best_gen)

            history.append({
                "generation": gen,
                "best_fitness": round(best_overall[0], 2),
                "avg_fitness": round(avg_fit, 2),
                "best_cost_pkr": best_overall[3]["total_cost_pkr"],
                "best_solar_pct": best_overall[3]["solar_utilization_pct"],
            })

            next_pop = [copy.deepcopy(scored[i][1]) for i in range(min(4, len(scored)))]

            while len(next_pop) < self.population_size:
                p1 = self._tournament_select(scored)
                p2 = self._tournament_select(scored)
                child = self._crossover(p1, p2)
                child = self._mutate(child)
                next_pop.append(child)

            population = next_pop

        best_fit, best_chrom, best_viol, best_energy = best_overall
        _, viol_messages = check_hard_constraints(
            best_chrom,
            self.config,
            self.solar_by_hour,
            self.outages_by_feeder,
            self.unavailable_instructors,
        )

        rooms_map = {r["id"]: r for r in self.config["rooms"]}
        slots_map = {s["index"]: s for s in self.config["time_slots"]}
        power_tags = best_energy["assignment_power_source"]

        enriched_schedule = []
        for item in best_chrom:
            c = self.courses_map[item["course_id"]]
            r = rooms_map[item["room_id"]]
            s = slots_map[item["slot_index"]]
            enriched_schedule.append({
                "course_id": c["id"],
                "code": c["code"],
                "title": c["title"],
                "instructor": c["instructor"],
                "batch": c["batch"],
                "type": c["type"],
                "slot_index": s["index"],
                "hour": s["hour"],
                "time_label": s["label"],
                "room_id": r["id"],
                "room_name": r["name"],
                "feeder": r["feeder"],
                "load_kw": max(float(r["load_kw"]), float(c["base_load_kw"])),
                "power_source": power_tags.get(c["id"], "SOLAR"),
            })

        enriched_schedule.sort(key=lambda x: (x["slot_index"], x["room_id"]))

        cost_saved = round(max(0.0, baseline_energy["total_cost_pkr"] - best_energy["total_cost_pkr"]), 1)
        diesel_saved = round(max(0.0, baseline_energy["diesel_liters"] - best_energy["diesel_liters"]), 2)
        solar_gain = round(best_energy["solar_utilization_pct"] - baseline_energy["solar_utilization_pct"], 1)

        return {
            "best_fitness": best_fit,
            "hard_violations": best_viol,
            "violation_details": viol_messages,
            "schedule": enriched_schedule,
            "energy_summary": {k: v for k, v in best_energy.items() if k != "assignment_power_source"},
            "baseline_comparison": {
                "baseline_cost_pkr": baseline_energy["total_cost_pkr"],
                "optimized_cost_pkr": best_energy["total_cost_pkr"],
                "cost_saved_pkr": cost_saved,
                "baseline_diesel_liters": baseline_energy["diesel_liters"],
                "optimized_diesel_liters": best_energy["diesel_liters"],
                "diesel_saved_liters": diesel_saved,
                "baseline_solar_pct": baseline_energy["solar_utilization_pct"],
                "optimized_solar_pct": best_energy["solar_utilization_pct"],
                "solar_utilization_gain_pct": solar_gain,
                "baseline_violations": baseline_viol,
            },
            "convergence_history": history,
        }
