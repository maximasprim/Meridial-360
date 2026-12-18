# Advisor: insights, rations and the AI assistant

The Advisor (sidebar: **Advisor**) has three layers. Only the last needs an AI service.

| Layer | What it does | Needs AI? |
|---|---|---|
| **Insights** | Finds what needs attention from your own records: batches behind target, animals that stopped gaining, milk drops and rejected milk, feed running out, expense spikes, overdue customer debts. Each comes with the evidence and suggested actions. | No |
| **Ration optimiser** | Works out the cheapest ration that meets a ration profile, from your feed library and stock. Plain calculation (linear programming), checked against brute force in the tests. | No |
| **AI assistant** | Writes the daily briefing, explains a finding, answers questions about your farm, drafts payment reminders, and explains a ration in plain words. | Yes |

## Turning the AI assistant on

1. In `apps/api/.env` set `AI_PROVIDER=gemini` and `GEMINI_API_KEY=...`, then restart the API. `pip install -r requirements.txt` first (this release adds `scipy`).
2. Confirm `AI_MODEL` is a current model name in Google AI Studio (names change).
3. Run `alembic upgrade head`.
4. As the Farm Owner: **Advisor -> Settings -> Test the connection** (sends no farm data), then **switch the AI assistant on**.

Until step 4 nothing is sent to the AI service. Switching it off stops it immediately.

## What the assistant can see

Only what the signed-in person may already open, through a few read-only tools (tag numbers, weights and growth, milk totals, stock and feed use, finance totals; a customer's name and amount owed for reminders). Never phone numbers or e-mail addresses. It cannot change any record. A person without finance access cannot get finance data through it. Usage is capped per farm per day and per month (`AI_DAILY_REQUEST_CAP`, `AI_MONTHLY_TOKEN_CAP`) and shown under Settings.

## Rations: set up before first use

1. **Advisor -> Feeds and profiles -> Load starter templates** adds typical feeds and three draft profiles. They use **typical values, not lab results**, and carry **no prices**.
2. Add your prices (or link a feed to a stock item so it takes its cost and stock from Inventory). Replace the nutrient values with lab results where you have them and tick "verified".
3. Have a nutritionist confirm each profile's requirements, then **Approve** it. The optimiser only works from approved profiles; editing an approved profile sends it back to draft.
4. **Rations -> Find the cheapest ration.** Results made from unverified values are marked low-confidence.

Safety limits hold whatever a profile says: total dry matter is fixed, minerals are capped at 3% of dry matter, unpriced feeds are left out (never treated as free), and a nutrient a feed has no value for counts as zero.

## Permissions

| Permission | Who has it by default |
|---|---|
| `advisor.view` | Farm Owner, Farm Manager, Livestock Manager, Crop Manager, Veterinarian, Accountant, Inventory Manager |
| `advisor.run` (uses the farm's AI allowance) | Farm Owner, Farm Manager, Livestock Manager |
| `advisor.manage` (feed library, approve profiles, AI switch) | Farm Owner |

Insights are filtered per area by the person's other permissions (weights, dairy, inventory, finance).

## What the advisor is not

It gives suggestions to consider. It does not diagnose illness or advise treatment (it says to call a vet), and a ration is a calculated suggestion to be confirmed by a nutritionist, with a gradual changeover. Every AI suggestion is stored with the facts it used so you can accept or dismiss it and say how useful it was (History tab).
