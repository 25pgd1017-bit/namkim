"""평가용 기준: 같은 제약에서 버려지는 무게가 가장 적은 배정을 최소 비용 유량으로 구한다.

비서는 빠른 그리디(소비기한이 이른 것부터)로 판단한다. 평가 세트의 정답은 이 최적 배정으로 매기므로
정답이 비서의 출력을 베끼지 않는다. 제약은 비서와 같다.
- 집에서 먹는 끼니마다 서로 다른 재료를 per_meal개까지, 재료마다 1끼 분량씩
- 재료는 소비기한 날짜 이전 끼니에만 배정
그래프: 출발점 → 재료(용량 = 남은 끼니, 비용 = -1끼 무게) → 끼니(용량 1) → 도착점(용량 per_meal)
비용이 음수인 경로가 남지 않을 때까지 벨만-포드 최단 경로로 흘려 먹는 무게를 최대로 만든다.
"""
from __future__ import annotations

from datetime import datetime

from . import core


def _mcmf(n: int, edges: list[list], s: int, t: int) -> None:
    # edges: [to, cap, cost, rev_index] per node list
    while True:
        dist = [float("inf")] * n
        inq = [False] * n
        prev = [None] * n
        dist[s] = 0
        queue = [s]
        inq[s] = True
        while queue:  # SPFA (벨만-포드 큐 변형)
            u = queue.pop(0)
            inq[u] = False
            for k, (v, cap, cost, _) in enumerate(edges[u]):
                if cap > 0 and dist[u] + cost < dist[v] - 1e-9:
                    dist[v] = dist[u] + cost
                    prev[v] = (u, k)
                    if not inq[v]:
                        inq[v] = True
                        queue.append(v)
        if dist[t] >= -1e-9:  # 더 흘려도 먹는 무게가 늘지 않음
            return
        f, v = float("inf"), t
        while v != s:
            u, k = prev[v]
            f = min(f, edges[u][k][1])
            v = u
        v = t
        while v != s:
            u, k = prev[v]
            edges[u][k][1] -= f
            rv = edges[u][k][3]
            edges[v][rv][1] += f
            v = u


def optimal_waste(state: dict, now: datetime, include_tentative: bool = False) -> dict:
    live = [i for i in state["fridge"] if i["status"] == "fresh" and i["left"] > 0 and not i.get("unsure")]
    if not live:
        return {"grams": 0, "waste": []}
    end = max(core.d(i["expiry"]) for i in live)
    sl = [x for x in core.slots(state["profile"], state["calendar"], now, end, include_tentative) if not x["blocked"]]
    per = state["profile"]["per_meal"]
    S, items0, slots0 = 0, 1, 1 + len(live)
    T = slots0 + len(sl)
    n = T + 1
    edges: list[list] = [[] for _ in range(n)]

    def add(u, v, cap, cost):
        edges[u].append([v, cap, cost, len(edges[v])])
        edges[v].append([u, 0, -cost, len(edges[u]) - 1])

    src_edge = {}
    for a, it in enumerate(live):
        src_edge[it["id"]] = (S, len(edges[S]))
        add(S, items0 + a, it["left"], -it["grams"] / it["portions"])
        for b, x in enumerate(sl):
            if it["expiry"] >= x["date"]:
                add(items0 + a, slots0 + b, 1, 0)
    for b in range(len(sl)):
        add(slots0 + b, T, per, 0)
    _mcmf(n, edges, S, T)
    waste = []
    for it in live:
        u, k = src_edge[it["id"]]
        left_units = edges[u][k][1]
        if left_units:
            g = round(it["grams"] * left_units / it["portions"])
            waste.append({"name": it["name"], "units": left_units, "grams": g})
    return {"grams": sum(w["grams"] for w in waste), "waste": waste}
