### Prototype

**You own the design decision, not the code.** The prototype is a throwaway instrument.

When another playbook's step runs this, return the alternatives, evidence, recommendation and throwaway artifact to that playbook. If there is no decision to test, return that finding. Leave the next task to the caller.

The one playbook where the Laziness Protocol's "smallest change" and the verification bar invert. Speed over polish, code quality does not matter, no planning. The rigor is in picking the right design cheaply. Propose variations the user didn't ask for, throw an approach away and try another.

1. **Decision named.** The question the prototype exists to answer is written down, with the assumption it tests and the observation that would disprove it. Scope which layout, which interaction, which density, or for an empirical fork which behavior, timing, or approach. If there is no decision to make, skip the prototype. For a standalone prototype, route to [Feature](feature.md).
2. **Directions chosen.** When the design space is open, the user has picked directions from references before anything is built. Search for prior art, summarize a moodboard of themes, palettes, and layouts, let the user pick. Skip when the direction is set.
3. **Built to throw away.** The variants exist in an isolated scratch directory, separate from production source. For a visual decision, vanilla HTML/CSS/JS or the lightest stack that renders the idea, CDN deps, a dev server with hot reload. For a behavioral or timing decision, the smallest script that exercises the question. No production framework, no tests, no abstractions.
4. **Comparable.** Alternatives sit side by side behind one control. When comparing alternatives, build them behind one switcher (buttons or a keypress), each variant labeled.
5. **Observed.** The thing being decided has been seen on the matching surface, not asserted. For a visual decision, screenshot each variant via the control skill and drive the interaction. For a behavioral or timing decision, observe the thing you are deciding by logging the timing, printing the output, or watching the render. The observation is the test here, not an assertion.
   - For an interactive or visual prototype, use $workshop to return an [interactive walkthrough](../../workshop/references/interactive-workshop.md#interactive-walkthrough) of the alternatives. Reuse the caller’s workshop when possible. Capture the starting state, the action and the distinguishing result. For a timing or behavioral comparison, show the observed result for each route. Check the replay and return it alongside the runnable artifact. Keep the operator’s choice separate.
6. **Decided.** The user has the alternatives, the tradeoffs, and a recommendation, and the chosen direction is handed on. The output is the decision plus the throwaway artifact, not shippable code. For a standalone prototype with a settled shape, hand the chosen direction to **Feature** for the real build. When a standalone prototype still needs a shape, run $architect instead.

**Reply:** the variants explored, the evidence (screenshots for a visual decision, the observed output or timing for a behavioral one), tradeoffs, your recommendation, and the scratch path. Say plainly that the prototype is throwaway.
