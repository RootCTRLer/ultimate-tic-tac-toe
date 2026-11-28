# Ultimate Tic-Tac-Toe

Play: https://ultimate-tic-tac-toe-ochre.vercel.app

Play as X against the trained bot (O). The existing 3D board calls a stateless
Python endpoint, which validates the move history using the original game engine
and searches 5,000 simulations for the bot's reply.

## Run locally

```sh
npm ci
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python api/play.py
```

In another terminal, run `npm run dev` and open http://localhost:3000.
Next.js forwards `/api/play` to the Python server on port 8000 during development.

## Deploy

Run `npx vercel login`, then `npm run deploy`. Vercel serves the Next.js frontend
and `api/play.py` under the same domain. No database or model API key is needed.

## Model

`backend/model.npz` contains the deployed checkpoint's weights from iteration
2,221 (44,346 accumulated self-play games). After an earlier 4,096-game
search-teacher fine-tune, these weights received 24 training passes over the
training split of 6,144 additional teacher games, followed by one update with
the original trainer. Teacher games are separate from the self-play count.
NumPy runs the same 208-input policy/value network;
`backend/bot.py` preserves its PUCT search and tactical checks. The original game
engine is copied unchanged into `backend/ultimate_tic_tac_toe.py`.

The model export is about 526 KB and contains no replay data or optimizer state.
It is a deployment snapshot: future training does not change the hosted bot until
the weights are exported again and the site is redeployed. Move time depends on
the server and position; the first request can take longer while it starts.

`POST /api/play` accepts `{"moves": [40], "side": "X"}` and returns the complete
board, legal moves, winner, and updated history including the bot's reply.
Actions use `9 * small_board + cell`, with both indices numbered row-major 0–8.
