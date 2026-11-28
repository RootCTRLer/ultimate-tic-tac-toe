"""NumPy inference for the trained policy/value network and its PUCT search."""

from functools import lru_cache
import math
from pathlib import Path

import numpy as np


def encode(game):
    """208 inputs: two occupancy planes, routing, and four board statuses."""
    cells = np.asarray(game.serialize()[:81])
    routing = np.zeros(10, dtype=np.float32)
    routing[game.current_board + 1] = 1
    status = np.zeros((9, 4), dtype=np.float32)
    for board in range(9):
        status[board, game.isBoardWon(board) + 1] = 1
    return np.concatenate((cells == 1, cells == -1, routing, status.ravel()))


class PolicyValueNet:
    def __init__(self, weights):
        self.weights = weights

    def __call__(self, state):
        weights = self.weights
        # Single-state matrix/vector products need no BLAS worker pool.
        hidden = np.maximum(0, np.einsum('oi,i->o', weights['trunk.0.weight'], state)
                            + weights['trunk.0.bias'])
        hidden = np.maximum(0, np.einsum('oi,i->o', weights['trunk.2.weight'], hidden)
                            + weights['trunk.2.bias'])
        logits = np.einsum('oi,i->o', weights['policy.weight'], hidden) + weights['policy.bias']
        value = np.tanh(np.einsum('oi,i->o', weights['value.weight'], hidden)
                        + weights['value.bias'])
        return logits, float(value[0])


@lru_cache(maxsize=1)
def load_model():
    with np.load(Path(__file__).with_name('model.npz'), allow_pickle=False) as saved:
        weights = {name: saved[name] for name in (
            'trunk.0.weight', 'trunk.0.bias', 'trunk.2.weight', 'trunk.2.bias',
            'policy.weight', 'policy.bias', 'value.weight', 'value.bias')}
        metadata = {'iteration': int(saved['iteration']), 'games': int(saved['games']),
                    'accepted': True}
    for weight in weights.values():
        weight.flags.writeable = False
    return PolicyValueNet(weights), metadata


class Node:
    def __init__(self, prior=1.0):
        self.prior = prior
        self.visits = 0
        self.value_sum = 0.0  # From this node's player-to-move perspective.
        self.children = {}


def expand(node, game, model):
    if game.outcome():
        return 0.0 if game.outcome() == 2 else float(game.outcome())
    actions = list(game.legal_moves())
    winning = [action for action in actions if game.copy().play_unchecked(action) == 1]
    if winning:
        node.children = {action: Node(1.0 / len(winning)) for action in winning}
        return 1.0
    logits, value = model(encode(game))
    legal_logits = logits[actions]
    priors = np.exp(legal_logits - legal_logits.max())
    priors /= priors.sum()
    node.children = {action: Node(float(prior)) for action, prior in zip(actions, priors)}
    return value


def search(game, model, simulations=5000):
    """Use the training project's search, with noise disabled for play."""
    if simulations < 1:
        raise ValueError('simulations must be positive')
    if not game.legal_mask():
        raise ValueError('cannot search a finished game')
    winning = [action for action in game.legal_moves()
               if game.copy().play_unchecked(action) == 1]
    if winning:
        policy = np.zeros(81, dtype=np.float32)
        policy[winning] = 1.0 / len(winning)
        return policy
    root = Node()
    expand(root, game, model)
    safe = {}
    for action, child in root.children.items():
        state = game.copy()
        state.play_unchecked(action)
        if not any(state.copy().play_unchecked(reply) == 1
                   for reply in state.legal_moves()):
            safe[action] = child
    if safe and len(safe) < len(root.children):
        root.children = safe
        total = sum(child.prior for child in safe.values())
        for child in safe.values():
            child.prior = child.prior / total if total else 1.0 / len(safe)

    for _ in range(simulations):
        state = game.copy()
        node = root
        path = [node]
        while node.children:
            exploration = 1.5 * math.sqrt(max(1, node.visits))
            action, node = max(node.children.items(), key=lambda item: (
                -item[1].value_sum / max(1, item[1].visits)
                + exploration * item[1].prior / (1 + item[1].visits)))
            state.play_unchecked(action)
            path.append(node)
        value = expand(node, state, model)
        for visited in reversed(path):
            visited.visits += 1
            visited.value_sum += value
            value = -value

    policy = np.zeros(81, dtype=np.float32)
    for action, child in root.children.items():
        policy[action] = child.visits
    return policy / policy.sum()
