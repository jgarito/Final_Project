import simpy
import random
import math

SHEETS_PER_STACK = 200
STACKS_PER_LOAD = 4


def make_params():
    p = {
        "sim_time": 4800,
        "warmup": 120,
        "lot_mean": 8000,
        "lot_sd": 6000,
        "lot_min": 1000,
        "p_complex": 0.35,
        "rdc_speed": 240,
        "mr_simple_mean": 20,
        "mr_simple_sd": 10,
        "mr_complex_mean": 45,
        "mr_complex_sd": 25,
        "mr_factor": 1.0,
        "rdc_mtbf_simple": 25,
        "rdc_mtbf_complex": 12,
        "rdc_mttr": 3,
        "stk_time": 0.20,
        "stk_mtbf": 240,
        "stk_mttr": 6,
        "brk_time": 0.95,
        "brk_mtbf": 120,
        "brk_mttr": 5,
        "lf_time": 2.8,
        "lf_mtbf": 90,
        "lf_mttr": 4,
        "str_time": 1.6,
        "str_mtbf": 60,
        "str_mttr": 3,
        "b1": 3,
        "b2": 4,
        "b3": 2,
    }
    return p


def lognorm(mean, sd, rng):
    sigma2 = math.log(1 + (sd / mean) ** 2)
    mu = math.log(mean) - sigma2 / 2
    return rng.lognormvariate(mu, math.sqrt(sigma2))


class Machine:
    def __init__(self, env, name, mtbf, mttr, seed):
        self.env = env
        self.name = name
        self.mtbf = mtbf
        self.mttr = mttr
        self.rng = random.Random(seed)
        self.ttf = self.rng.expovariate(1.0 / mtbf)
        self.state = "starved"
        self.last_change = 0
        self.time_in = {"working": 0, "makeready": 0, "down": 0, "blocked": 0, "starved": 0}
        self.log = []

    def set_state(self, new_state):
        now = self.env.now
        if now > self.last_change:
            self.time_in[self.state] = self.time_in[self.state] + now - self.last_change
            self.log.append([self.last_change, now, self.state])
        self.state = new_state
        self.last_change = now


def work(env, m, t):
    left = t
    while left > 0.000001:
        if m.ttf <= left:
            m.set_state("working")
            yield env.timeout(m.ttf)
            left = left - m.ttf
            m.set_state("down")
            repair = lognorm(m.mttr, m.mttr * 0.5, m.rng)
            yield env.timeout(repair)
            m.ttf = m.rng.expovariate(1.0 / m.mtbf)
        else:
            m.set_state("working")
            yield env.timeout(left)
            m.ttf = m.ttf - left
            left = 0


def rdc(env, line, p):
    m = line["rdc"]
    rng = line["job_rng"]
    job = 0
    while True:
        job = job + 1
        lot = lognorm(p["lot_mean"], p["lot_sd"], rng)
        if lot < p["lot_min"]:
            lot = p["lot_min"]
        n_stacks = math.ceil(lot / SHEETS_PER_STACK)
        if rng.random() < p["p_complex"]:
            mr = lognorm(p["mr_complex_mean"], p["mr_complex_sd"], rng)
            m.mtbf = p["rdc_mtbf_complex"]
        else:
            mr = lognorm(p["mr_simple_mean"], p["mr_simple_sd"], rng)
            m.mtbf = p["rdc_mtbf_simple"]
        m.set_state("makeready")
        yield env.timeout(mr * p["mr_factor"])
        for i in range(n_stacks):
            yield env.process(work(env, m, SHEETS_PER_STACK / p["rdc_speed"]))
            last = False
            if i == n_stacks - 1:
                last = True
            stack = {"job": job, "last": last}
            m.set_state("blocked")
            yield line["hopper"].put(stack)
        line["jobs_done"] = line["jobs_done"] + 1


def stacker(env, line, p):
    m = line["stk"]
    while True:
        m.set_state("starved")
        stack = yield line["hopper"].get()
        yield env.process(work(env, m, p["stk_time"]))
        m.set_state("blocked")
        yield line["b1"].put(stack)


def breaker(env, line, p):
    m = line["brk"]
    while True:
        m.set_state("starved")
        stack = yield line["b1"].get()
        t = m.rng.triangular(p["brk_time"] * 0.85, p["brk_time"] * 1.2, p["brk_time"])
        yield env.process(work(env, m, t))
        m.set_state("blocked")
        yield line["b2"].put(stack)


def load_former(env, line, p):
    m = line["lf"]
    while True:
        load = []
        done = False
        while done == False:
            m.set_state("starved")
            stack = yield line["b2"].get()
            load.append(stack)
            if len(load) == STACKS_PER_LOAD or stack["last"] == True:
                done = True
        yield env.process(work(env, m, p["lf_time"]))
        m.set_state("blocked")
        yield line["b3"].put(len(load))


def strapper(env, line, p):
    m = line["st"]
    while True:
        m.set_state("starved")
        n = yield line["b3"].get()
        yield env.process(work(env, m, p["str_time"]))
        if env.now > p["warmup"]:
            line["stacks_out"] = line["stacks_out"] + n
            line["loads_out"] = line["loads_out"] + 1


def wip_check(env, line, p):
    while True:
        yield env.timeout(5)
        if env.now > p["warmup"]:
            wip = len(line["hopper"].items) + len(line["b1"].items) + len(line["b2"].items)
            wip = wip + len(line["b3"].items) * STACKS_PER_LOAD
            line["wip"].append(wip)


def run_once(p, seed):
    env = simpy.Environment()
    line = {}
    line["job_rng"] = random.Random(seed)
    line["hopper"] = simpy.Store(env, capacity=1)
    line["b1"] = simpy.Store(env, capacity=p["b1"])
    line["b2"] = simpy.Store(env, capacity=p["b2"])
    line["b3"] = simpy.Store(env, capacity=p["b3"])
    line["rdc"] = Machine(env, "RDC", p["rdc_mtbf_simple"], p["rdc_mttr"], seed * 10 + 1)
    line["stk"] = Machine(env, "Stacker", p["stk_mtbf"], p["stk_mttr"], seed * 10 + 2)
    line["brk"] = Machine(env, "Breaker", p["brk_mtbf"], p["brk_mttr"], seed * 10 + 3)
    line["lf"] = Machine(env, "Load former", p["lf_mtbf"], p["lf_mttr"], seed * 10 + 4)
    line["st"] = Machine(env, "Strapper", p["str_mtbf"], p["str_mttr"], seed * 10 + 5)
    line["machines"] = [line["rdc"], line["stk"], line["brk"], line["lf"], line["st"]]
    line["stacks_out"] = 0
    line["loads_out"] = 0
    line["jobs_done"] = 0
    line["wip"] = []

    env.process(rdc(env, line, p))
    env.process(stacker(env, line, p))
    env.process(breaker(env, line, p))
    env.process(load_former(env, line, p))
    env.process(strapper(env, line, p))
    env.process(wip_check(env, line, p))
    env.run(until=p["sim_time"])

    for m in line["machines"]:
        m.set_state(m.state)
    return line


def active_periods(m):
    periods = []
    start = None
    end = None
    for piece in m.log:
        a = piece[0]
        b = piece[1]
        state = piece[2]
        if state == "working" or state == "makeready" or state == "down":
            if start is None:
                start = a
                end = b
            elif abs(a - end) < 0.000001:
                end = b
            else:
                periods.append([start, end])
                start = a
                end = b
        else:
            if start is not None:
                periods.append([start, end])
                start = None
    if start is not None:
        periods.append([start, end])
    return periods


def bottleneck_shares(line, start_time, end_time):
    names = []
    all_periods = []
    spot = []
    counts = []
    for m in line["machines"]:
        names.append(m.name)
        all_periods.append(active_periods(m))
        spot.append(0)
        counts.append(0)

    t = start_time
    steps = 0
    while t < end_time:
        best = -1
        best_len = 0
        for k in range(len(names)):
            periods = all_periods[k]
            i = spot[k]
            while i < len(periods) and periods[i][1] <= t:
                i = i + 1
            spot[k] = i
            if i < len(periods) and periods[i][0] <= t:
                length = periods[i][1] - periods[i][0]
                if length > best_len:
                    best_len = length
                    best = k
        if best != -1:
            counts[best] = counts[best] + 1
        steps = steps + 1
        t = t + 0.5

    shares = {}
    for k in range(len(names)):
        shares[names[k]] = counts[k] / steps
    return shares


def run_scenario(p, reps=30, check_bottleneck=True):
    results = {"sheets": [], "wip": [], "jobs": [], "states": [], "bn": []}
    for r in range(reps):
        line = run_once(p, 1000 + r)
        results["sheets"].append(line["stacks_out"] * SHEETS_PER_STACK)
        results["wip"].append(sum(line["wip"]) / len(line["wip"]))
        results["jobs"].append(line["jobs_done"])
        states = {}
        for m in line["machines"]:
            states[m.name] = {}
            for s in m.time_in:
                states[m.name][s] = m.time_in[s] / p["sim_time"]
        results["states"].append(states)
        if check_bottleneck:
            results["bn"].append(bottleneck_shares(line, p["warmup"], p["sim_time"]))
    return results


def mean_ci(values):
    n = len(values)
    avg = sum(values) / n
    total = 0
    for v in values:
        total = total + (v - avg) ** 2
    sd = math.sqrt(total / (n - 1))
    half = 2.045 * sd / math.sqrt(n)
    return [avg, half]


if __name__ == "__main__":
    p = make_params()
    res = run_scenario(p, reps=30)
    print("sheets per week:", mean_ci(res["sheets"]))
