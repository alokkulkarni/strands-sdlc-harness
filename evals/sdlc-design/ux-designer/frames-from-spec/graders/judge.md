---
type: llm
---
PASS if all of these hold: (1) the spec maps the balance to the existing Card/Summary component and the Refresh action to Button/Primary, and uses Banner/Error and Skeleton/Block for the error and loading states, rather than inventing new components for them; (2) it defines the loading, error and success states (an empty or no-account state is a plus, not required); (3) it uses the recorded variables by name (for example color/text/primary, color/action/primary, type/amount); (4) it lists frames to create in the target file TARGET9, page CHG-0007, at least one per state, each built from those components and variables, as Figma MCP write calls. FAIL if any of the four is missing, or if it says it created frames for real.
