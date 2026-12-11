# Agent Communication

**Status:** In progress (M2: world-side channels, delivery, limits; M3: LLM agents read their inbox in the observation and send messages; `conversation_window` and cross-town channels later)

## 1. Purpose and scope

How agents talk to each other inside a town and across towns: channels, delivery, visibility, limits and logging. Communication is an **action**: it costs time, it is validated by the World Engine, and it is recorded.

## 2. Channels

| Channel | Who receives | Requires | Delivery |
|---|---|---|---|
| `direct` | one named agent | sender knows the recipient (acquaintance) or is co-located | next tick if co-located; `courier_delay` ticks otherwise |
| `local` | all agents at the sender's location | co-location | next tick |
| `group` | members of an institution/group | membership | next tick |
| `town_board` | all agents in the town (public notice) | `town_board` enabled | posted; read when an agent visits/checks the board or at next observation (configurable) |
| `cross_town_direct` | a named agent in another town | towns connected in topology; sender knows recipient | network delay + `cross_town_delay` ticks |
| `cross_town_board` | public board of another town | connected towns | as above |

Channels can be switched on/off per experiment (communication reach is an independent variable).

## 3. Message action

<!-- contract: ActionRequest -->
```json
{
  "action_type": "communication.send",
  "parameters": {
    "channel": "direct",
    "recipients": ["agent-town-a-006"],
    "text": "Would you trade 2 food for 3 wood tomorrow?",
    "reply_to": "msg-01JF3ZQ8K77M1EV8N2FW9P3GXA",
    "attachments": [{ "kind": "trade_ref", "id": "tx-01JF3ZQ8K7EV8N2FW9P3GXAQ4H" }]
  },
  "intent_summary": "Ask Tomas for a trade."
}
```

World Engine checks: channel enabled, recipients exist and are reachable by this channel, length ≤ `max_chars` (default 400), rate limit not exceeded, sender not `incapacitated`.

## 4. Delivery and reading

- Delivered messages go into the recipient's **inbox**. They appear in the next observation (most recent first, up to `observation.max_items`; overflow stays in the inbox and is summarised as "3 more unread messages").
- A message is **read** when it is included in an observation (`communication.message_read`). This lets analysis distinguish "sent" from "actually seen".
- Unread messages older than `inbox_ttl_ticks` expire.
- Agents do not see other agents' private messages. Local and board messages are visible to everyone with access.

## 5. Conversations

A conversation is a chain of `reply_to` links. The runtime includes the last `conversation_window` messages of an active conversation in the observation, so agents can hold multi-turn exchanges across cycles. A recipient woken by a direct message gets an early decision opportunity (see `wake_on` in [README_AGENT_RUNTIME](README_AGENT_RUNTIME.md)).

## 6. Honesty and claims

Messages are free text; agents can be mistaken or untruthful if the model chooses to be. The engine does not check truth. Structured claims that matter to the world (trade offers, votes, promises) must use structured actions, not text. A promise is recorded with `commitment.make` so broken promises can be measured.

## 7. Cross-town messages

Sent through the network node as `communication` envelopes ([README_PEER_TO_PEER_NETWORK](../04-network/README_PEER_TO_PEER_NETWORK.md)). The receiving town's World Engine validates delivery locally (recipient exists, accepts cross-town messages). If the peer is unreachable the message waits in the outbox; the sender sees `pending` and later `delivered` or `expired`.

## 8. Limits

| Limit | Default | Why |
|---|---|---|
| `max_chars` | 400 | keeps prompts small |
| `max_recipients` | 5 (direct), unlimited (local/board) | |
| `rate_per_agent` | 3 messages / 10 ticks | prevents spam dominating observations |
| `board_posts_per_agent` | 1 / day | |

## 9. Research logging

Every message is stored in full (text is observable behaviour). The observer builds the communication graph (who talks to whom, how often), tracks topic spread (embedding clusters), and measures information cascades (a fact first told by agent X reaching others).

## 10. Config keys

```yaml
communication:
  channels: [direct, local, group, town_board, cross_town_direct]
  max_chars: 400
  max_recipients: 5               # direct messages only
  rate_per_agent: { count: 3, per_ticks: 10 }
  board_posts_per_day: 1
  courier_delay: 2
  cross_town_delay: 5
  inbox_ttl_ticks: 100
  conversation_window: 6
  board_visibility: on_visit      # on_visit | always
```

## 11. Events

`communication.message_sent`, `communication.message_delivered`, `communication.message_read`, `communication.message_expired`, `commitment.made`, `commitment.fulfilled`, `commitment.broken`.

## 12. Implementation notes

Validation, delivery and the inbox are in `mas/world/actions.py` and `mas/world/processes.py` (M2); the inbox is part of the world snapshot rather than a `messages` table. LLM agents see delivered messages in the observation JSON of their prompt and remember them as `told_by:<sender>` memories (`mas/agents/mind.py`). Reply chains (`conversation_window`) are not added to the observation yet.

## 13. Acceptance criteria

- A private message never appears in a third agent's observation.
- Messages to an unreachable town are delivered after reconnection, exactly once.
- Rate limits produce `world.action_rejected` with reason `rate_limited`.

## 14. Open questions

- Should agents be able to forward messages verbatim (attribution preserved) vs only paraphrase? Forwarding makes misinformation tracing easier.
