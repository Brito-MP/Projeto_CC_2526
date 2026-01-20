from collections import deque

# ==========================================================
# network_topology.py
# Descreve a topologia CORE e fornece metadados derivadas
# para facilitar o encaminhamento no TelemetryStream.
# ==========================================================

MOTHERSHIP = {
    "interfaces": {
        "eth0": {"ip": "10.0.5.20", "mask": 24, "connected_to": "Satellite2"},
        "eth1": {"ip": "10.0.6.20", "mask": 24, "connected_to": "Satellite3"},
        "eth2": {"ip": "10.0.7.20", "mask": 24, "connected_to": "Satellite4"},
        "GC": {"ip": "172.16.1.1", "mask": 24, "connected_to": "SatelliteGC"},
    },
    "port": 9090,
}

GROUND_CONTROL = {
    "interfaces": {
        "Satellite": {"ip": "172.16.2.2", "mask": 24, "connected_to": "SatelliteGC"},
    },
    # Ajusta se o listener do GroundControl usar outra porta.
    "port": 9092,
}

SATELLITES = {
    "Satellite1": {
        "interfaces": {
            "eth0": {"ip": "10.0.2.2", "mask": 24, "connected_to": "Satellite10"},
            "eth1": {"ip": "10.0.4.1", "mask": 24, "connected_to": "Satellite2"},
        },
        "port": 8081,
    },
    "Satellite2": {
        "interfaces": {
            "eth0": {"ip": "10.0.4.2", "mask": 24, "connected_to": "Satellite1"},
            "eth1": {"ip": "10.0.5.1", "mask": 24, "connected_to": "MotherShip"},
            "eth2": {"ip": "10.0.14.1", "mask": 24, "connected_to": "Satellite3"},
            "eth3": {"ip": "10.0.12.2", "mask": 24, "connected_to": "Satellite9"},
        },
        "port": 8082,
    },
    "Satellite3": {
        "interfaces": {
            "eth0": {"ip": "10.0.6.1", "mask": 24, "connected_to": "MotherShip"},
            "eth1": {"ip": "10.0.13.1", "mask": 24, "connected_to": "Satellite8"},
            "eth2": {"ip": "10.0.14.2", "mask": 24, "connected_to": "Satellite2"},
            "eth3": {"ip": "10.0.15.1", "mask": 24, "connected_to": "Satellite4"},
        },
        "port": 8083,
    },
    "Satellite4": {
            "interfaces": {
            "eth0": {"ip": "10.0.7.1", "mask": 24, "connected_to": "MotherShip"},
            "eth1": {"ip": "10.0.15.2", "mask": 24, "connected_to": "Satellite3"},
            "eth2": {"ip": "10.0.16.1", "mask": 24, "connected_to": "Satellite7"},
            "eth3": {"ip": "10.0.17.1", "mask": 24, "connected_to": "Satellite5"},
        },
        "port": 8084,
    },
    "Satellite5": {
        "interfaces": {
            "eth0": {"ip": "10.0.17.2", "mask": 24, "connected_to": "Satellite4"},
            "eth1": {"ip": "10.0.18.1", "mask": 24, "connected_to": "Satellite6"},
        },
        "port": 8085,
    },
    "Satellite6": {
        "interfaces": {
            "eth0": {"ip": "10.0.18.2", "mask": 24, "connected_to": "Satellite5"},
            "eth1": {"ip": "10.0.19.1", "mask": 24, "connected_to": "Satellite7"},
            "eth2": {"ip": "10.0.21.1", "mask": 24, "connected_to": "Rover1"},
        },
        "port": 8086,
    },
    "Satellite7": {
        "interfaces": {
            "eth0": {"ip": "10.0.16.2", "mask": 24, "connected_to": "Satellite4"},
            "eth1": {"ip": "10.0.19.2", "mask": 24, "connected_to": "Satellite6"},
            "eth2": {"ip": "10.0.20.1", "mask": 24, "connected_to": "Rover1"},
            "eth3": {"ip": "10.0.22.1", "mask": 24, "connected_to": "Satellite8"},
        },
        "port": 8087,
    },
    "Satellite8": {
        "interfaces": {
            "eth0": {"ip": "10.0.9.1", "mask": 24, "connected_to": "Rover2"},
            "eth1": {"ip": "10.0.13.2", "mask": 24, "connected_to": "Satellite3"},
            "eth2": {"ip": "10.0.22.2", "mask": 24, "connected_to": "Satellite7"},
            "eth3": {"ip": "10.0.23.1", "mask": 24, "connected_to": "Satellite9"},
        },
        "port": 8088,
    },
    "Satellite9": {
        "interfaces": {
            "eth0": {"ip": "10.0.8.1", "mask": 24, "connected_to": "Rover2"},
            "eth1": {"ip": "10.0.11.1", "mask": 24, "connected_to": "Satellite10"},
            "eth2": {"ip": "10.0.12.1", "mask": 24, "connected_to": "Satellite2"},
            "eth3": {"ip": "10.0.23.2", "mask": 24, "connected_to": "Satellite8"},
        },
        "port": 8089,
    },
    "Satellite10": {
        "interfaces": {
            "eth0": {"ip": "10.0.1.1", "mask": 24, "connected_to": "Rover3"},
            "eth1": {"ip": "10.0.2.1", "mask": 24, "connected_to": "Satellite1"},
            "eth2": {"ip": "10.0.10.1", "mask": 24, "connected_to": "Rover2"},
            "eth3": {"ip": "10.0.11.2", "mask": 24, "connected_to": "Satellite9"},
        },
        "port": 8090,
    },
    "SatelliteGC": {
        "interfaces": {
            "MotherShip": {"ip": "172.16.1.2", "mask": 24, "connected_to": "MotherShip"},
            "GC": {"ip": "172.16.2.1", "mask": 24, "connected_to": "GroundControl"},
        },
        "port": 9091,
    },
}

ROVERS = {
    "Rover1": {
        "interfaces": {
            "eth0": {"ip": "10.0.20.20", "mask": 24, "connected_to": "Satellite7"},
            "eth1": {"ip": "10.0.21.20", "mask": 24, "connected_to": "Satellite6"},
        },
        "port": 10001,
    },
    "Rover2": {
        "interfaces": {
            "eth0": {"ip": "10.0.8.20", "mask": 24, "connected_to": "Satellite9"},
            "eth1": {"ip": "10.0.9.20", "mask": 24, "connected_to": "Satellite8"},
            "eth2": {"ip": "10.0.10.20", "mask": 24, "connected_to": "Satellite10"},
        },
        "port": 10002,
    },
    "Rover3": {
        "interfaces": {
            "eth0": {"ip": "10.0.1.20", "mask": 24, "connected_to": "Satellite10"},
        },
        "port": 10003,
    },
}

ROVER_NAME_TO_ID = {"Rover1": 1, "Rover2": 2, "Rover3": 3}


def _all_nodes():
    nodes = {"MotherShip": MOTHERSHIP}
    nodes.update({"GroundControl": GROUND_CONTROL})
    nodes.update(SATELLITES)
    nodes.update(ROVERS)
    return nodes


def _find_peer_ip(node_id: str, peer_id: str):
    node_cfg = _all_nodes().get(node_id, {})
    for iface in node_cfg.get("interfaces", {}).values():
        if iface["connected_to"] == peer_id:
            return iface["ip"]
    return None


def _build_neighbor_entry(local_id: str, neighbor_id: str):
    nodes = _all_nodes()
    if neighbor_id not in nodes:
        return None

    neighbor_cfg = nodes[neighbor_id]
    ip = _find_peer_ip(neighbor_id, local_id)
    if ip is None:
        return None

    if neighbor_id == "MotherShip":
        neighbor_type = "mothership"
    elif neighbor_id == "GroundControl":
        neighbor_type = "groundcontrol"
    elif neighbor_id in SATELLITES:
        neighbor_type = "satellite"
    else:
        neighbor_type = "rover"

    return {
        "ip": ip,
        "port": neighbor_cfg.get("port"),
        "type": neighbor_type,
    }


def _build_topology():
    topology = {}
    for sat_id, cfg in SATELLITES.items():
        neighbors = {}
        for iface in cfg["interfaces"].values():
            neighbor_id = iface["connected_to"]
            entry = _build_neighbor_entry(sat_id, neighbor_id)
            if entry:
                neighbors[neighbor_id] = entry
        topology[sat_id] = {
            "bind_ip": "0.0.0.0",
            "port": cfg["port"],
            "neighbors": neighbors,
        }
    return topology


def _build_routing_graph():
    graph = {node: set() for node in SATELLITES}
    graph["MotherShip"] = set()
    for sat_id, cfg in SATELLITES.items():
        for iface in cfg["interfaces"].values():
            neighbor = iface["connected_to"]
            if neighbor in SATELLITES or neighbor == "MotherShip":
                graph[sat_id].add(neighbor)
                graph.setdefault(neighbor, set()).add(sat_id)
    return graph


def _compute_next_hops(graph):
    next_hops = {}
    visited = {"MotherShip"}
    queue = deque(["MotherShip"])

    while queue:
        current = queue.popleft()
        for neighbor in graph.get(current, []):
            if neighbor in visited:
                continue
            visited.add(neighbor)
            queue.append(neighbor)
            if neighbor != "MotherShip":
                next_hops[neighbor] = current
    return next_hops


def _build_rover_uplinks():
    uplinks = {}
    for rover_id in ROVERS:
        options = []
        for sat_id, sat_cfg in SATELLITES.items():
            for iface in sat_cfg["interfaces"].values():
                if iface["connected_to"] == rover_id:
                    options.append(
                        {
                            "satellite": sat_id,
                            "ip": iface["ip"],
                            "port": sat_cfg["port"],
                        }
                    )
        uplinks[rover_id] = options
    return uplinks


TOPOLOGY = _build_topology()
DEFAULT_ROUTES = _compute_next_hops(_build_routing_graph())
for sat_id, cfg in TOPOLOGY.items():
    cfg["next_hop"] = DEFAULT_ROUTES.get(sat_id)

ROVER_UPLINKS = _build_rover_uplinks()
