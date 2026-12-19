--------------------------- MODULE ElegantReview ---------------------------
EXTENDS Naturals, FiniteSets

CONSTANT LegacyGate

Groups == {"logic", "ideas", "system"}
Methods(g) == CASE g = "logic" -> 1..9
                [] g = "ideas" -> 10..18
                [] OTHER -> 19..30
Coverage(groups) == UNION {Methods(g) : g \in groups}

FourConditions == {"no-contradiction", "no-omission", "coherence", "dependencies"}
LegacyChecks == {"tests", "gaps-pass", "no-missing", "no-regressions"}
RequiredChecks == LegacyChecks \cup FourConditions \cup
    {"arrays-present", "agents-success", "gaps-exit", "coverage", "records-match", "protected"}

(* Each verification outcome represents one observed failure class, or success.
   The concrete implementation additionally checks hashes, schemas and file changes. *)
Outcomes == {RequiredChecks} \cup {RequiredChecks \ {c} : c \in RequiredChecks}

VARIABLES phase, analyzed, rounds, checks, patchVersion, verifiedVersion, approved
vars == <<phase, analyzed, rounds, checks, patchVersion, verifiedVersion, approved>>

Init == /\ phase = "reset"
        /\ analyzed = {}
        /\ rounds = 0
        /\ checks = {}
        /\ patchVersion = 0
        /\ verifiedVersion = 0
        /\ approved = FALSE

ResetDone == /\ phase = "reset"
             /\ phase' = "analysis"
             /\ UNCHANGED <<analyzed, rounds, checks, patchVersion, verifiedVersion, approved>>

Analyze(g) == /\ phase = "analysis"
              /\ g \in Groups \ analyzed
              /\ analyzed' = analyzed \cup {g}
              /\ UNCHANGED <<phase, rounds, checks, patchVersion, verifiedVersion, approved>>

BeginImprovement == /\ phase = "analysis"
                    /\ Coverage(analyzed) = 1..30
                    /\ phase' = "improve"
                    /\ rounds' = 1
                    /\ UNCHANGED <<analyzed, checks, patchVersion, verifiedVersion, approved>>

Verify == /\ phase = "improve"
          /\ checks' \in Outcomes
          /\ phase' = "verified"
          /\ verifiedVersion' = patchVersion
          /\ approved' = FALSE
          /\ UNCHANGED <<analyzed, rounds, patchVersion>>

GateOK == IF LegacyGate THEN LegacyChecks \subseteq checks
          ELSE /\ RequiredChecks \subseteq checks
               /\ patchVersion = verifiedVersion
               /\ Coverage(analyzed) = 1..30

ChangePatch == /\ phase \in {"verified", "eligible"}
               /\ patchVersion = verifiedVersion
               /\ patchVersion' = patchVersion + 1
               /\ UNCHANGED <<phase, analyzed, rounds, checks, verifiedVersion, approved>>

Gate == /\ phase = "verified"
        /\ GateOK
        /\ phase' = "eligible"
        /\ UNCHANGED <<analyzed, rounds, checks, patchVersion, verifiedVersion, approved>>

Approve == /\ phase = "eligible"
           /\ ~approved
           /\ approved' = TRUE
           /\ UNCHANGED <<phase, analyzed, rounds, checks, patchVersion, verifiedVersion>>

Apply == /\ phase = "eligible"
         /\ approved
         /\ GateOK
         /\ phase' = "applied"
         /\ UNCHANGED <<analyzed, rounds, checks, patchVersion, verifiedVersion, approved>>

Retry == /\ phase \in {"verified", "eligible"}
         /\ ~GateOK
         /\ rounds < 3
         /\ phase' = "improve"
         /\ rounds' = rounds + 1
         /\ checks' = {}
         /\ approved' = FALSE
         /\ UNCHANGED <<analyzed, patchVersion, verifiedVersion>>

Stop == /\ phase \in {"verified", "eligible"}
        /\ ~GateOK
        /\ rounds = 3
        /\ phase' = "stopped"
        /\ UNCHANGED <<analyzed, rounds, checks, patchVersion, verifiedVersion, approved>>

Next == ResetDone \/ (\E g \in Groups : Analyze(g)) \/ BeginImprovement \/ Verify
        \/ ChangePatch \/ Gate \/ Approve \/ Apply \/ Retry \/ Stop

Spec == Init /\ [][Next]_vars

TypeOK == /\ phase \in {"reset", "analysis", "improve", "verified", "eligible", "applied", "stopped"}
          /\ analyzed \subseteq Groups
          /\ rounds \in 0..3
          /\ checks \subseteq RequiredChecks
          /\ patchVersion \in 0..3
          /\ verifiedVersion \in 0..3
          /\ approved \in BOOLEAN

AnalysisBeforeImprovement == (phase \in {"improve", "verified", "eligible", "applied", "stopped"})
                            => (Coverage(analyzed) = 1..30 /\ rounds > 0)

SafeApply == (phase = "applied") =>
    /\ analyzed = Groups
    /\ FourConditions \subseteq checks
    /\ RequiredChecks \subseteq checks
    /\ patchVersion = verifiedVersion
    /\ approved

=============================================================================
