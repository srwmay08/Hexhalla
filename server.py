import asyncio
import json
import logging
import uuid
import math
import websockets

logging.basicConfig(level=logging.INFO)


class HexSphere:
    """
    Generates a true Goldberg Polyhedron (Spherical Hex Grid).
    Subdivisions = 2 yields 162 total tiles (12 Pentagons, 150 Hexagons).
    """
    def __init__(self, subdivisions=2):
        self.t = (1.0 + math.sqrt(5.0)) / 2.0
        self.vertices = [
            (-1, self.t, 0), (1, self.t, 0), (-1, -self.t, 0), (1, -self.t, 0),
            (0, -1, self.t), (0, 1, self.t), (0, -1, -self.t), (0, 1, -self.t),
            (self.t, 0, -1), (self.t, 0, 1), (-self.t, 0, -1), (-self.t, 0, 1)
        ]
        self.vertices = [self._normalize(v) for v in self.vertices]

        self.faces = [
            (0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11),
            (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8),
            (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9),
            (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1)
        ]

        # Subdivide the icosphere
        for _ in range(subdivisions):
            self.faces = self._subdivide(self.vertices, self.faces)

        # The centers of the icosphere faces become the corners of our Hex/Pent tiles
        self.corners = [self._normalize(self._get_center(f)) for f in self.faces]

        self.tiles = {}
        # The vertices of the icosphere become the centers of our Hex/Pent tiles
        for v_idx in range(len(self.vertices)):
            adjacent_face_indices = [i for i, f in enumerate(self.faces) if v_idx in f]
            sorted_face_indices = self._sort_faces(v_idx, adjacent_face_indices)
            
            tile_corners = [self.corners[i] for i in sorted_face_indices]
            shape = "pentagon" if len(tile_corners) == 5 else "hexagon"
            center = self.vertices[v_idx]
            
            # Latitude-based biomes
            biome = "plains"
            if abs(center[1]) > 0.65:
                biome = "ice"
            elif abs(center[1]) < 0.30:
                biome = "jungle"
                
            self.tiles[str(v_idx)] = {
                "id": str(v_idx),
                "center": center,
                "corners": tile_corners,
                "shape": shape,
                "biome": biome,
                "owner": None,
                "building": None,
                "neighbors": []
            }

        # Calculate perfect geometric adjacency
        for i in self.tiles:
            i_idx = int(i)
            faces_i = set(f_idx for f_idx, f in enumerate(self.faces) if i_idx in f)
            for j in self.tiles:
                if i != j:
                    j_idx = int(j)
                    faces_j = set(f_idx for f_idx, f in enumerate(self.faces) if j_idx in f)
                    if len(faces_i.intersection(faces_j)) == 2:
                        self.tiles[i]["neighbors"].append(j)

    def _normalize(self, v):
        length = math.sqrt(v[0]**2 + v[1]**2 + v[2]**2)
        if length == 0: return v
        return (v[0]/length, v[1]/length, v[2]/length)

    def _get_center(self, face):
        v1, v2, v3 = self.vertices[face[0]], self.vertices[face[1]], self.vertices[face[2]]
        return ((v1[0]+v2[0]+v3[0])/3.0, (v1[1]+v2[1]+v3[1])/3.0, (v1[2]+v2[2]+v3[2])/3.0)

    def _subdivide(self, vertices, faces):
        new_faces = []
        cache = {}
        def get_midpoint(v1_idx, v2_idx):
            pair = tuple(sorted([v1_idx, v2_idx]))
            if pair in cache: return cache[pair]
            v1, v2 = vertices[v1_idx], vertices[v2_idx]
            mid = self._normalize(((v1[0]+v2[0])/2, (v1[1]+v2[1])/2, (v1[2]+v2[2])/2))
            vertices.append(mid)
            new_idx = len(vertices) - 1
            cache[pair] = new_idx
            return new_idx

        for face in faces:
            a, b, c = face
            ab, bc, ca = get_midpoint(a, b), get_midpoint(b, c), get_midpoint(c, a)
            new_faces.extend([(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)])
        return new_faces

    def _sort_faces(self, v_idx, face_indices):
        normal = self.vertices[v_idx]
        ref_vec = (1.0, 0.0, 0.0) if abs(normal[0]) < 0.9 else (0.0, 1.0, 0.0)
        dot = normal[0]*ref_vec[0] + normal[1]*ref_vec[1] + normal[2]*ref_vec[2]
        u = self._normalize((ref_vec[0]-dot*normal[0], ref_vec[1]-dot*normal[1], ref_vec[2]-dot*normal[2]))
        v = (normal[1]*u[2]-normal[2]*u[1], normal[2]*u[0]-normal[0]*u[2], normal[0]*u[1]-normal[1]*u[0])
        
        def get_angle(f_idx):
            c = self.corners[f_idx]
            return math.atan2(c[0]*v[0] + c[1]*v[1] + c[2]*v[2], c[0]*u[0] + c[1]*u[1] + c[2]*u[2])
            
        return sorted(face_indices, key=get_angle)


class Player:
    def __init__(self, player_id):
        self.player_id = player_id
        self.gold = 0
        self.wood = 0
        self.science = 0
        self.workers = 1
        self.is_ready = False

    def to_dict(self):
        return {
            "player_id": self.player_id, "gold": self.gold, "wood": self.wood,
            "science": self.science, "workers": self.workers, "is_ready": self.is_ready
        }


class GameEngine:
    def __init__(self):
        self.players = {}
        self.turn_number = 1
        self.max_turns = 100
        self.apocalypse_start = 90
        # Initialize the true mathematical spherical grid
        self.board = HexSphere(subdivisions=2).tiles

    def add_player(self, player_id):
        self.players[player_id] = Player(player_id)

    def remove_player(self, player_id):
        if player_id in self.players:
            del self.players[player_id]

    def handle_expand(self, player_id, node_id):
        player = self.players.get(player_id)
        if not player or player.workers <= 0: return False
        if node_id not in self.board: return False

        target_node = self.board[node_id]
        if target_node["owner"] is not None: return False
            
        owned_nodes = [n_id for n_id, data in self.board.items() if data["owner"] == player_id]
        
        if owned_nodes:
            if not any(adj in owned_nodes for adj in target_node["neighbors"]):
                return False

        target_node["owner"] = player_id
        player.workers -= 1
        return True

    def set_player_ready(self, player_id):
        if player_id in self.players:
            self.players[player_id].is_ready = True
            self.check_all_ready()

    def check_all_ready(self):
        if not self.players: return
        if all(p.is_ready for p in self.players.values()):
            self.process_turn()

    def process_turn(self):
        self.turn_number += 1
        self.harvest_resources()
        self.process_military_routing()
        
        for player in self.players.values():
            player.workers = 1
            player.is_ready = False

    def harvest_resources(self):
        for data in self.board.values():
            owner_id = data["owner"]
            if owner_id and owner_id in self.players:
                player = self.players[owner_id]
                player.gold += 10
                player.wood += 5

    def process_military_routing(self):
        pass

    def get_state(self):
        return {
            "turn_number": self.turn_number,
            "apocalypse_start": self.apocalypse_start,
            "players": {pid: p.to_dict() for pid, p in self.players.items()},
            "board": self.board
        }


engine = GameEngine()
connected_clients = set()


async def broadcast_state():
    if not connected_clients: return
    message = json.dumps({"type": "STATE_UPDATE", "data": engine.get_state()})
    for client in list(connected_clients):
        try:
            await client.send(message)
        except websockets.exceptions.ConnectionClosed:
            connected_clients.remove(client)


async def client_handler(websocket):
    player_id = str(uuid.uuid4())
    connected_clients.add(websocket)
    engine.add_player(player_id)
    logging.info(f"Player joined: {player_id}")
    
    await websocket.send(json.dumps({"type": "INIT", "player_id": player_id}))
    await broadcast_state()

    try:
        async for message in websocket:
            data = json.loads(message)
            if data.get("type") == "ACTION_EXPAND":
                if engine.handle_expand(player_id, data.get("id")):
                    await broadcast_state()
            elif data.get("type") == "ACTION_READY":
                engine.set_player_ready(player_id)
                await broadcast_state()
    except websockets.exceptions.ConnectionClosed:
        logging.info(f"Player left: {player_id}")
    finally:
        connected_clients.remove(websocket)
        engine.remove_player(player_id)
        engine.check_all_ready()
        await broadcast_state()


async def main():
    server = await websockets.serve(client_handler, "localhost", 8765)
    logging.info("WebSocket server started on ws://localhost:8765")
    await asyncio.gather(server.wait_closed())


if __name__ == "__main__":
    asyncio.run(main())