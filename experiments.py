import json
import math
import random
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from boxline_sim import make_params, run_scenario, mean_ci, lognorm

REPS = 30
NAMES = ["RDC", "Stacker", "Breaker", "Load former", "Strapper"]
STATES = ["working", "makeready", "down", "blocked", "starved"]


def average_states(res):
    out = {}
    for name in NAMES:
        out[name] = {}
        for s in STATES:
            total = 0
            for rep in res["states"]:
                total = total + rep[name][s]
            out[name][s] = total / len(res["states"])
    return out


def average_bottleneck(res):
    out = {}
    for name in NAMES:
        total = 0
        for rep in res["bn"]:
            total = total + rep[name]
        out[name] = total / len(res["bn"])
    return out


scenario_names = ["Baseline", "A: Bigger conveyors", "B: Faster breaker", "C: Makeready -40%",
                  "D: C + faster breaker", "E: C + B + conveyors"]

scenario_params = []

p = make_params()
scenario_params.append(p)

p = make_params()
p["b1"] = 8
p["b2"] = 10
p["b3"] = 4
scenario_params.append(p)

p = make_params()
p["brk_time"] = 0.75
scenario_params.append(p)

p = make_params()
p["mr_factor"] = 0.6
scenario_params.append(p)

p = make_params()
p["mr_factor"] = 0.6
p["brk_time"] = 0.75
scenario_params.append(p)

p = make_params()
p["mr_factor"] = 0.6
p["brk_time"] = 0.75
p["b1"] = 8
p["b2"] = 10
p["b3"] = 4
scenario_params.append(p)

summary = {}
all_sheets = {}
for i in range(len(scenario_names)):
    name = scenario_names[i]
    res = run_scenario(scenario_params[i], REPS)
    all_sheets[name] = res["sheets"]
    summary[name] = {}
    summary[name]["sheets"] = mean_ci(res["sheets"])
    summary[name]["wip"] = mean_ci(res["wip"])
    summary[name]["jobs"] = mean_ci(res["jobs"])
    summary[name]["states"] = average_states(res)
    summary[name]["bn"] = average_bottleneck(res)
    print(name, round(summary[name]["sheets"][0]), summary[name]["bn"])

base = summary["Baseline"]["sheets"][0]
for name in scenario_names:
    summary[name]["gain_pct"] = 100 * (summary[name]["sheets"][0] - base) / base
    if name != "Baseline":
        diffs = []
        for r in range(REPS):
            diffs.append(all_sheets[name][r] - all_sheets["Baseline"][r])
        summary[name]["paired_diff"] = mean_ci(diffs)

buf_sizes = [1, 2, 3, 4, 6, 8, 10, 12]
buf_current = []
buf_faster = []
for b in buf_sizes:
    p = make_params()
    p["b1"] = b
    p["b2"] = b
    res = run_scenario(p, REPS, False)
    buf_current.append(mean_ci(res["sheets"]))

    p = make_params()
    p["b1"] = b
    p["b2"] = b
    p["mr_factor"] = 0.6
    res = run_scenario(p, REPS, False)
    buf_faster.append(mean_ci(res["sheets"]))

mr_factors = [1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3]
mr_old_breaker = []
mr_new_breaker = []
bn_old_breaker = []
bn_new_breaker = []
for f in mr_factors:
    p = make_params()
    p["mr_factor"] = f
    res = run_scenario(p, REPS)
    mr_old_breaker.append(mean_ci(res["sheets"]))
    bn_old_breaker.append(average_bottleneck(res))

    p = make_params()
    p["mr_factor"] = f
    p["brk_time"] = 0.75
    res = run_scenario(p, REPS)
    mr_new_breaker.append(mean_ci(res["sheets"]))
    bn_new_breaker.append(average_bottleneck(res))

bp = make_params()
mr_mean = (1 - bp["p_complex"]) * bp["mr_simple_mean"] + bp["p_complex"] * bp["mr_complex_mean"]
rng = random.Random(7)
total_stacks = 0
for i in range(200000):
    lot = lognorm(bp["lot_mean"], bp["lot_sd"], rng)
    if lot < bp["lot_min"]:
        lot = bp["lot_min"]
    total_stacks = total_stacks + math.ceil(lot / 200)
stacks_per_job = total_stacks / 200000
run_min = stacks_per_job * 200 / bp["rdc_speed"]
jam_rate = (1 - bp["p_complex"]) / bp["rdc_mtbf_simple"] + bp["p_complex"] / bp["rdc_mtbf_complex"]
jam_min = run_min * jam_rate * bp["rdc_mttr"]
cycle = mr_mean + run_min + jam_min
hand_sheets = (bp["sim_time"] - bp["warmup"]) / cycle * stacks_per_job * 200
verify = {"mr_mean": mr_mean, "stacks_per_job": stacks_per_job, "run_min": run_min,
          "jam_min": jam_min, "cycle": cycle, "hand_sheets": hand_sheets}
print("hand calc:", round(hand_sheets), "sim:", round(base))

output = {
    "summary": summary,
    "verify": verify,
    "sweep_buf": {"1.0": buf_current, "0.6": buf_faster},
    "sweep_mr": {"0.95": mr_old_breaker, "0.75": mr_new_breaker},
    "bn_mr": {"0.95": bn_old_breaker, "0.75": bn_new_breaker},
    "buf_sizes": buf_sizes,
    "mr_factors": mr_factors,
}
f = open("results.json", "w")
json.dump(output, f, indent=1)
f.close()

plt.figure(figsize=(6, 3))
values = []
for name in scenario_names:
    values.append(summary[name]["sheets"][0] / 1000)
labels = ["Baseline", "A", "B", "C", "D", "E"]
plt.bar(labels, values, color="gray", edgecolor="black")
plt.ylabel("Sheets per week (thousands)")
plt.xlabel("Scenario")
plt.ylim(0, 800)
plt.tight_layout()
plt.savefig("fig_scenarios.png", dpi=200)
plt.close()

reduction = []
for f in mr_factors:
    reduction.append(round(100 * (1 - f)))
out1 = []
out2 = []
for i in range(len(mr_factors)):
    out1.append(mr_old_breaker[i][0] / 1000)
    out2.append(mr_new_breaker[i][0] / 1000)

plt.figure(figsize=(6, 3))
plt.plot(reduction, out1, "o-", color="black", label="Current breaker")
plt.plot(reduction, out2, "s--", color="black", label="Faster breaker")
plt.xlabel("Makeready reduction (%)")
plt.ylabel("Sheets per week (thousands)")
plt.legend()
plt.tight_layout()
plt.savefig("fig_makeready.png", dpi=200)
plt.close()

print("done")
