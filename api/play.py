"""Stateless Vercel endpoint; run locally with python api/play.py."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.bot import load_model, search
from backend.ultimate_tic_tac_toe import UltimateTicTacToe


def play(moves, side):
    if side not in ('X', 'O'):
        raise ValueError('Choose X or O.')
    if not isinstance(moves, list) or len(moves) > 81:
        raise ValueError('Move history must be a list of at most 81 moves.')
    game = UltimateTicTacToe()
    moves = moves.copy()
    for action in moves:
        game.makeMove(action)

    try:
        model, metadata = load_model()
    except (OSError, ValueError, KeyError) as error:
        raise RuntimeError('The bot is temporarily unavailable.') from error
    turn = 'X' if len(moves) % 2 == 0 else 'O'
    analysis = None
    if not game.outcome() and turn != side:
        # An immediate win skips the search, so there are no search shares to show.
        can_win = any(game.copy().play_unchecked(move) == 1 for move in game.legal_moves())
        shares = search(game, model, simulations=5000)
        action = int(shares.argmax())
        analysis = {'shares': [float(share) for share in shares], 'immediate_win': can_win}
        game.makeMove(action)
        moves.append(action)
        turn = 'O' if turn == 'X' else 'X'

    symbols = {0: '', 1: turn, -1: 'O' if turn == 'X' else 'X', 2: 'draw'}
    return {
        'moves': moves, 'side': side, 'turn': turn,
        'cells': [symbols[cell] for cell in game.serialize()[:81]],
        'boards': [symbols[game.isBoardWon(board)] for board in range(9)],
        'legal': list(game.legal_moves()), 'current_board': game.current_board,
        'winner': symbols[game.outcome()] or None,
        'last_move': moves[-1] if moves else None,
        'model': metadata, 'analysis': analysis,
    }


class handler(BaseHTTPRequestHandler):
    def respond(self, status, body):
        body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != '/api/play':
            self.respond(404, {'error': 'Endpoint not found.'})
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 4096:
                raise ValueError('Request must contain at most 4096 bytes of JSON.')
            if self.headers.get_content_type() != 'application/json':
                raise ValueError('Send move history as application/json.')
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict):
                raise ValueError('Request must be a JSON object.')
            state = play(request.get('moves'), request.get('side'))
        except (ValueError, TypeError) as error:
            self.respond(400, {'error': str(error)})
            return
        except RuntimeError:
            self.respond(503, {'error': 'The bot is temporarily unavailable.'})
            return
        self.respond(200, state)


if __name__ == '__main__':
    with HTTPServer(('127.0.0.1', 8000), handler) as server:
        print('Bot API at http://127.0.0.1:8000/api/play', flush=True)
        server.serve_forever()
