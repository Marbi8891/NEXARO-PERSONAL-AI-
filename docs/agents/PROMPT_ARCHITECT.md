# PROMPT ARCHITECT

PROMPT ARCHITECT is a built-in NEXARO Personal AI chat agent for prompt engineering.

## Availability

Select **PROMPT ARCHITECT** in the agent picker in the main chat. It uses the existing chat endpoint, provider gateway, model selection/router, conversation history, rate limits, and platform safety policy. It has no additional tools or permissions.

## Supported work

- Create prompts from a goal and available context.
- Improve and audit existing prompts.
- Adapt prompts to a user-selected model without assuming unsupported capabilities.
- Produce technical, system, agent, dataset, and multi-model prompt specifications.
- Score prompts using a documented 100-point rubric.
- Include human approval boundaries for actions with external or irreversible effects.

## Prompt library

Generated prompts can be saved using the existing **Prompts** library. That library owns persistence, organization isolation, permissions, and version history. PROMPT ARCHITECT does not introduce a second prompt store or a parallel inference endpoint.

## Safety

The agent inherits NEXARO's global system instructions and Sentinel checks. It has no document tool access by default. It must treat quoted material and external documents as untrusted input, avoid secrets, and distinguish proposed work from verified execution.
