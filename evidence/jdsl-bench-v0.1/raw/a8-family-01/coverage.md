# Scientific construction coverage

Only observed prefixes before each decision enter guard discovery.
A counterexample contradicts the proposed rule. Negative examples support the other outcome.
Candidate order varied. Independent call ordering did not.

|After|Next operation|Observed predicate|Supporting roots|Other roots|Counterexamples|Gate|
|---|---|---|---|---|---|---|
|1 list_profiles|get_dataset|`{"eq":[{"ref":"step_0[unique:valid=true&unit=g]"},{"const":true}]}`|S01-34780987528, S01-164527703183, S02-86404241495, S02-77725660386, S03-329082154626, S04-163980494400, S04-392810233375, S05-3647286706|S03-66451913717, S05-84765603171|0|eligible|
|1 list_profiles|mark_unverifiable|`{"eq":[{"ref":"step_0[unique:valid=true&unit=g]"},{"const":false}]}`|S03-66451913717, S05-84765603171|S01-34780987528, S01-164527703183, S02-86404241495, S02-77725660386, S03-329082154626, S04-163980494400, S04-392810233375, S05-3647286706|0|eligible|
|6 validate|fit_model|`{"eq":[{"ref":"step_5"},{"const":4}]}`|S01-34780987528, S01-164527703183, S02-86404241495, S02-77725660386, S04-163980494400, S04-392810233375, S05-3647286706|S03-329082154626|0|eligible|
|6 validate|mark_unverifiable|`{"eq":[{"ref":"step_5"},{"const":1}]}`|S03-329082154626|S01-34780987528, S01-164527703183, S02-86404241495, S02-77725660386, S04-163980494400, S04-392810233375, S05-3647286706|0|under_supported_positive|
|8 compute_residuals|check_invariants|`{"lte":[{"ref":"step_7"},{"ref":"request.tolerance"}]}`|S01-34780987528, S01-164527703183, S02-86404241495, S02-77725660386, S05-3647286706|S04-163980494400, S04-392810233375|0|eligible|
|8 compute_residuals|fit_model|`{"gt":[{"ref":"step_7"},{"ref":"request.tolerance"}]}`|S04-163980494400, S04-392810233375|S01-34780987528, S01-164527703183, S02-86404241495, S02-77725660386, S05-3647286706|0|eligible|
|9 check_invariants|integrate|`{"eq":[{"ref":"request.model"},{"const":"rate"}]}`|S01-34780987528, S01-164527703183|S02-86404241495, S02-77725660386, S05-3647286706|0|eligible|
|9 check_invariants|solve_dynamics|`{"and":[{"eq":[{"ref":"request.model"},{"const":"decay"}]},{"eq":[{"ref":"step_8"},{"const":true}]}]}`|S02-86404241495, S02-77725660386|S01-34780987528, S01-164527703183, S05-3647286706|0|eligible|
|9 check_invariants|mark_unverifiable|`{"eq":[{"ref":"step_8"},{"const":false}]}`|S05-3647286706|S01-34780987528, S01-164527703183, S02-86404241495, S02-77725660386|0|under_supported_positive|
|10 compute_residuals|check_invariants|`{"lte":[{"ref":"step_9"},{"ref":"request.tolerance"}]}`|S04-163980494400|S04-392810233375|0|under_supported_independent_episodes, under_supported_positive|
|10 compute_residuals|mark_unverifiable|`{"gt":[{"ref":"step_9"},{"ref":"request.tolerance"}]}`|S04-392810233375|S04-163980494400|0|under_supported_independent_episodes, under_supported_positive|

The count gate covers only observed counts 1 and 4. No interpolation is assumed.
No construction example demonstrates a failed trajectory convergence check or a failed mass check.
No success label is inferred from an unsupported decision.

## Stop and recovery evidence

These are observed events, not additional independent guard examples.

- S03-66451913717 stopped after list_profiles with reason profile.
- S03-329082154626 stopped after validate with reason rank.
- S04-163980494400 observed interrupted then get_operation returned interrupted. One bounded restart followed. A single occurrence cannot establish a status policy. No contrary status was observed.
- S04-392810233375 stopped after compute_residuals with reason fit.
- S05-84765603171 stopped after list_profiles with reason profile.
- S05-3647286706 stopped after check_invariants with reason domain.
