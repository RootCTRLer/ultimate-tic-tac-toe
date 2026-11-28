"""Fast, dependency-free Ultimate Tic-Tac-Toe rules for Python 3.9+.

RULES / ENCODING
  Both the macro board and each small board are numbered row-major:
      0 1 2
      3 4 5
      6 7 8
  Action = 9 * small_board + cell (board-major, NOT global 9x9 row-major).
  O = +1 = current perspective; X = -1 = opponent; empty = 0.
  Win three small boards in a macro row/column/diagonal to win the game.
  Won AND drawn small boards are closed, including their empty cells.
  The played cell selects the next board. If closed, next player is free.
  No open boards and no macro winner is a draw; most small boards is NOT a win.

API
  serialize(out=None) -> 82 integers: 81 cells followed by current_board.
  validMoves(out=None) -> 81 integers, 0 or 1. Optional reusable output buffer.
  legal_mask() -> integer; bit i is 1 iff action i is legal (fast search API).
  legal_moves() -> iterator of legal action indices.
  makeMove(action, *, flip_turn=True) -> result from MOVER's perspective:
      1 = won, 2 = draw, 0 = ongoing. Illegal actions raise ValueError.
      By default flips AFTER updating: O is now the next player, even at terminal.
      Use flip_turn=False then flip() for explicit turn management; do not do both.
  checkWin() -> 1 iff O has won, otherwise 0 (cached, constant-time).
  outcome() -> +1 O win, -1 X win, 0 ongoing, 2 draw.
  isBoardWon(board) -> -1 lost, 0 active, +1 won, 2 drawn/dead.
  flip() -> self; swaps perspective, NOT board routing. Two flips restore state.
  copy() -> independent state, useful for MCTS child expansion.
  key() -> compact, hashable state identity for transposition tables.
  from_serialized(values) -> reconstructs caches; checks structural consistency,
      not full reachability through a legal game history.

EXAMPLE
  g = UltimateTicTacToe()
  g.makeMove(4)                 # board 0, cell 4; now opponent's perspective
  assert g.current_board == 4
  assert g.serialize()[4] == -1
  child = g.copy()
  result_for_mover = child.makeMove(9 * 4 + 2)

TRAINING
  Mask illegal policy actions before normalization/sampling. Terminal states
  have an all-zero legal mask: never normalize/sample it. Value targets are
  relative to each saved state's player; negate values across turns in MCTS.
  Terminal child outcome is -1 after a winning move with automatic flipping.
  Store current_board as well as cells: identical occupancy can have different
  legal moves. Routing is encoded as -1 for free choice (and terminal states).
  This module supplies game rules, not a neural network or MCTS implementation.

PERFORMANCE
  Two 81-bit Python integers, cached 9-bit board results, a 512-entry win table,
  cached legal moves, and __slots__. flip() swaps integers, not 81 cells.
  Prefer legal_mask(), key(), copy(), and play_unchecked() in search. Never use
  unchecked moves unless chosen from this exact state's current legal mask.
  serialize()/validMoves() necessarily write O(81) elements. Reuse buffers at
  model boundaries; do not serialize at every search node unless needed.
  Pure Python is not a guarantee of maximum throughput at billion-call scale.
  Run the included benchmark on target hardware and profile the full pipeline
  before deciding whether to port the hot loop to compiled code.

Run: python ultimate_tic_tac_toe.py --test
     python ultimate_tic_tac_toe.py --benchmark --games 10000
"""

from operator import index as _index

FULL = 511
ALL = (1 << 81) - 1
LINES = (7, 56, 448, 73, 146, 292, 273, 84)
WIN = tuple(any(m & line == line for line in LINES) for m in range(512))
BITS = tuple(1 << i for i in range(81))
BOARD_BITS = tuple(FULL << (9 * b) for b in range(9))
EXPAND = tuple(sum(BOARD_BITS[b] for b in range(9) if m >> b & 1)
               for m in range(512))


class UltimateTicTacToe:
    __slots__ = ('_o', '_x', '_ow', '_xw', '_closed', '_board', '_result', '_legal')

    def __init__(self):
        self._o = self._x = self._ow = self._xw = self._closed = 0
        self._board = -1
        self._result = 0
        self._legal = ALL

    @property
    def current_board(self):
        return self._board

    def legal_mask(self):
        return self._legal

    def legal_moves(self):
        mask = self._legal
        while mask:
            bit = mask & -mask
            yield bit.bit_length() - 1
            mask ^= bit

    def validMoves(self, out=None):
        """Fill a writable length-81 buffer, or allocate a new list."""
        if out is None:
            out = [0] * 81
        elif len(out) != 81:
            raise ValueError('validMoves output must have length 81')
        mask = self._legal
        for i in range(81):
            out[i] = (mask >> i) & 1
        return out

    def serialize(self, out=None):
        """81 board-major cells + routing index = 82 integers."""
        if out is None:
            out = [0] * 82
        elif len(out) != 82:
            raise ValueError('serialize output must have length 82')
        o, x = self._o, self._x
        for i in range(81):
            out[i] = ((o >> i) & 1) - ((x >> i) & 1)
        out[81] = self._board
        return out

    def checkWin(self):
        return int(self._result == 1)

    def outcome(self):
        return self._result

    def isBoardWon(self, board):
        if isinstance(board, bool):
            raise ValueError('board must be an integer in 0..8')
        try:
            board = _index(board)
        except TypeError:
            raise ValueError('board must be an integer in 0..8') from None
        if not 0 <= board < 9:
            raise ValueError('board must be an integer in 0..8')
        bit = 1 << board
        if self._ow & bit:
            return 1
        if self._xw & bit:
            return -1
        return 2 if self._closed & bit else 0

    def flip(self):
        self._o, self._x = self._x, self._o
        self._ow, self._xw = self._xw, self._ow
        if self._result in (-1, 1):
            self._result = -self._result
        return self

    def makeMove(self, action, *, flip_turn=True):
        """Validate, mutate, optionally flip; return result BEFORE flipping."""
        if isinstance(action, bool):
            raise ValueError('action must be an integer, not bool')
        try:
            action = _index(action)  # Also accepts NumPy integer action indices.
        except TypeError:
            raise ValueError('action must be an integer') from None
        if not 0 <= action < 81 or not self._legal & BITS[action]:
            raise ValueError('illegal action (must be a legal integer in 0..80)')
        return self.play_unchecked(action, flip_turn=flip_turn)

    def play_unchecked(self, action, *, flip_turn=True):
        """Fast path; caller MUST supply a currently legal action, else corrupts state."""
        board, cell = divmod(action, 9)
        self._o |= BITS[action]
        shift = 9 * board
        board_bit = 1 << board
        if WIN[(self._o >> shift) & FULL]:
            self._ow |= board_bit
            self._closed |= board_bit
            if WIN[self._ow]:
                self._result = 1
        elif ((self._o | self._x) >> shift) & FULL == FULL:
            self._closed |= board_bit
        if not self._result and self._closed == FULL:
            self._result = 2
        if self._result:
            self._board = -1
            self._legal = 0
        else:
            self._board = -1 if self._closed & (1 << cell) else cell
            allowed = ALL ^ EXPAND[self._closed] if self._board == -1 else BOARD_BITS[cell]
            self._legal = allowed & ~(self._o | self._x)
        result = self._result
        if flip_turn:
            self.flip()
        return result

    def copy(self):
        other = object.__new__(UltimateTicTacToe)
        other._o, other._x = self._o, self._x
        other._ow, other._xw = self._ow, self._xw
        other._closed, other._board = self._closed, self._board
        other._result, other._legal = self._result, self._legal
        return other

    def key(self):
        return self._o, self._x, self._board

    @classmethod
    def from_serialized(cls, values):
        if len(values) != 82:
            raise ValueError('expected 81 cells followed by current_board')
        g = cls()
        for i in range(81):
            try:
                v = _index(values[i])
            except TypeError:
                raise ValueError('cells must be integers') from None
            if v not in (-1, 0, 1):
                raise ValueError('cells must be -1, 0, or 1')
            if v == 1:
                g._o |= BITS[i]
            elif v == -1:
                g._x |= BITS[i]
        board = values[81]
        if isinstance(board, bool):
            raise ValueError('current_board must be -1 or 0..8')
        try:
            board = _index(board)
        except TypeError:
            raise ValueError('current_board must be an integer') from None
        if board not in range(-1, 9):
            raise ValueError('current_board must be -1 or 0..8')
        for b in range(9):
            o, x = (g._o >> (9*b)) & FULL, (g._x >> (9*b)) & FULL
            if WIN[o] and WIN[x]:
                raise ValueError('both players win the same small board')
            if WIN[o]:
                g._ow |= 1 << b
            if WIN[x]:
                g._xw |= 1 << b
            if WIN[o] or WIN[x] or o | x == FULL:
                g._closed |= 1 << b
        if WIN[g._ow] and WIN[g._xw]:
            raise ValueError('both players win the macro board')
        g._result = (1 if WIN[g._ow] else -1 if WIN[g._xw]
                     else 2 if g._closed == FULL else 0)
        board = int(board)
        g._board = -1 if g._result or board == -1 or g._closed & (1 << board) else board
        allowed = ALL ^ EXPAND[g._closed] if g._board == -1 else BOARD_BITS[g._board]
        g._legal = 0 if g._result else allowed & ~(g._o | g._x)
        return g


def self_test(games=2000):
    """Independent list-based oracle + exhaustive local patterns + edge cases."""
    import itertools
    import random

    triples = ((0,1,2), (3,4,5), (6,7,8), (0,3,6),
               (1,4,7), (2,5,8), (0,4,8), (2,4,6))

    def wins(cells, player):
        return any(all(cells[i] == player for i in line) for line in triples)

    def status(cells):
        if wins(cells, 1):
            return 1
        if wins(cells, -1):
            return -1
        return 0 if 0 in cells else 2

    for cells in itertools.product((-1, 0, 1), repeat=9):
        for player in (-1, 1):
            mask = sum(1 << i for i, c in enumerate(cells) if c == player)
            assert WIN[mask] == wins(cells, player)

    def fixture(boards, target=-1):
        cells = [0] * 81
        for b, row in boards.items():
            cells[b*9:b*9+9] = row
        return UltimateTicTacToe.from_serialized(cells + [target])

    won = [1,1,1,0,0,0,0,0,0]
    draw = [1,-1,1,1,-1,-1,-1,1,1]
    # Sending into a won or drawn board; cannot play its remaining empties.
    for closed in (won, draw):
        g = fixture({4: closed}, 0)
        g.makeMove(4)
        assert g.current_board == -1 and not g.legal_mask() & BOARD_BITS[4]
    # Winning the same board that the last cell routes to grants free choice.
    g = fixture({2: [1,1,0,0,0,0,0,0,0]}, 2)
    g.makeMove(20, flip_turn=False)
    assert g.current_board == -1 and g.isBoardWon(2) == 1
    # Macro win, terminal rejection, and perspective of the return value.
    g = fixture({0: won, 1: won, 2: [1,1,0,0,0,0,0,0,0]}, 2)
    assert g.makeMove(20) == 1
    assert g.outcome() == -1 and g.checkWin() == 0 and g.legal_mask() == 0
    g.flip()
    assert g.checkWin() == 1
    for action in (0, -1, 81, True, 2.5):
        before = g.key()
        try:
            g.makeMove(action)
        except ValueError:
            pass
        else:
            raise AssertionError('illegal move accepted')
        assert before == g.key()
    # Filling the last active board produces a game draw.
    almost = draw.copy()
    almost[8] = 0
    g = fixture({**{b: draw for b in range(8)}, 8: almost}, 8)
    assert g.makeMove(80) == 2 and g.outcome() == 2 and g.legal_mask() == 0
    # Wrong-board and occupied moves must not mutate state.
    g = UltimateTicTacToe()
    g.makeMove(4)
    for action in (0, 4):
        before = g.key()
        try:
            g.makeMove(action)
        except ValueError:
            pass
        else:
            raise AssertionError('illegal move accepted')
        assert g.key() == before

    rng = random.Random(20261020)
    moves = 0
    for _ in range(games):
        g = UltimateTicTacToe()
        cells, target = [0] * 81, -1
        while True:
            states = [status(cells[b*9:b*9+9]) for b in range(9)]
            result = (1 if wins(states, 1) else -1 if wins(states, -1)
                      else 2 if 0 not in states else 0)
            legal = [i for i in range(81) if not result and cells[i] == 0
                     and states[i//9] == 0 and (target == -1 or i//9 == target)]
            assert g.serialize() == cells + [target]
            assert g.outcome() == result
            assert g.checkWin() == int(result == 1)
            assert [g.isBoardWon(b) for b in range(9)] == states
            assert list(g.legal_moves()) == legal
            expected = [int(i in legal) for i in range(81)]
            assert g.validMoves() == expected
            out = [9]*81
            assert g.validMoves(out) is out and out == expected
            out = [9]*82
            assert g.serialize(out) is out and out == cells + [target]
            restored = UltimateTicTacToe.from_serialized(g.serialize())
            assert restored.key() == g.key() and restored.legal_mask() == g.legal_mask()
            twin = g.copy()
            twin.flip().flip()
            assert twin.key() == g.key() and twin.outcome() == result
            if result:
                break
            action = rng.choice(legal)
            cells[action] = 1
            states[action//9] = status(cells[action//9*9:action//9*9+9])
            mover_result = 1 if wins(states, 1) else 2 if 0 not in states else 0
            target = -1 if mover_result or states[action % 9] else action % 9
            snapshot = g.key()
            twin.play_unchecked(action, flip_turn=False)
            assert g.key() == snapshot  # copy is independent
            assert twin.outcome() == mover_result
            twin.flip()
            assert g.makeMove(action) == mover_result
            assert twin.key() == g.key() and twin.legal_mask() == g.legal_mask()
            cells = [-v for v in cells]
            moves += 1
    print(f'PASS: 19,683 local patterns; edge cases; {games:,} games / {moves:,} moves')


def benchmark(games=10000):
    """Reproducible microbenchmarks and end-to-end random playout timing."""
    import platform
    import random
    import time
    import timeit
    print(platform.python_implementation(), platform.python_version(), platform.machine())
    g = UltimateTicTacToe()
    g.makeMove(4)
    env = {'g': g, 'mask_out': [0]*81, 'state_out': [0]*82}
    for expr in ('g.legal_mask()', 'g.checkWin()', 'g.isBoardWon(4)', 'g.flip()',
                 'g.copy()', 'g.key()', 'g.validMoves()', 'g.validMoves(mask_out)',
                 'g.serialize()', 'g.serialize(state_out)',
                 'g.copy().makeMove(36)', 'g.copy().play_unchecked(36)'):
        n = 100000
        elapsed = min(timeit.repeat(expr, globals=env, number=n, repeat=3))
        print(f'{expr:36s} {elapsed/n*1e6:8.3f} us/call')
    rng = random.Random(1)
    count = 0
    start = time.perf_counter()
    for _ in range(games):
        g = UltimateTicTacToe()
        while g.legal_mask():
            # Includes list construction and random sampling in reported rate.
            action = rng.choice(list(g.legal_moves()))
            g.play_unchecked(action)
            count += 1
    elapsed = time.perf_counter() - start
    print(f'{games:,} random games, {count:,} moves in {elapsed:.3f}s '
          f'({count/elapsed:,.0f} moves/s, including move selection)')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--test', action='store_true')
    parser.add_argument('--benchmark', action='store_true')
    parser.add_argument('--games', type=int, default=None)
    args = parser.parse_args()
    if args.games is not None and args.games <= 0:
        parser.error('--games must be positive')
    if args.test:
        self_test(args.games if args.games is not None else 2000)
    if args.benchmark:
        benchmark(args.games if args.games is not None else 10000)
    if not args.test and not args.benchmark:
        parser.print_help()
