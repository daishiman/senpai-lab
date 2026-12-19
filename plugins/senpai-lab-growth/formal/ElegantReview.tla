--------------------------- MODULE ElegantReview ---------------------------
EXTENDS Naturals, FiniteSets

CONSTANT LegacyGate, ApplyPolicy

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

MaxPatch == 2
MaxVerify == 3
Patches == 0..MaxPatch
ChecksIds == 0..MaxVerify
Verdicts == {"pass", "needs_work", "blocked"}

(* pin: the binding the caller fixes before it starts the evaluator.
   It copies patch_sha256 and the SHA-256 of checks.json from the current checks.json. *)
NoPin == [on |-> FALSE, patch |-> 0, checks |-> 0]
Pins == {NoPin} \cup [on : {TRUE}, patch : Patches, checks : ChecksIds]

(* record: verify/evaluation.json. verdict is result.verdict; patch and checks are
   patch_sha256 and checks_sha256 of the record. "none" means the file does not exist. *)
NoRecord == [verdict |-> "none", patch |-> 0, checks |-> 0]
Records == {NoRecord} \cup [verdict : Verdicts, patch : Patches, checks : ChecksIds]

VARIABLES phase, analyzed, rounds, checks, patchVersion, verifiedVersion, checksId, approved, pin, record
vars == <<phase, analyzed, rounds, checks, patchVersion, verifiedVersion, checksId, approved, pin, record>>

Init == /\ phase = "reset"
        /\ analyzed = {}
        /\ rounds = 0
        /\ checks = {}
        /\ patchVersion = 0
        /\ verifiedVersion = 0
        /\ checksId = 0
        /\ approved = FALSE
        /\ pin = NoPin
        /\ record = NoRecord

ResetDone == /\ phase = "reset"
             /\ phase' = "analysis"
             /\ UNCHANGED <<analyzed, rounds, checks, patchVersion, verifiedVersion, checksId, approved, pin, record>>

Analyze(g) == /\ phase = "analysis"
              /\ g \in Groups \ analyzed
              /\ analyzed' = analyzed \cup {g}
              /\ UNCHANGED <<phase, rounds, checks, patchVersion, verifiedVersion, checksId, approved, pin, record>>

BeginImprovement == /\ phase = "analysis"
                    /\ Coverage(analyzed) = 1..30
                    /\ phase' = "improve"
                    /\ rounds' = 1
                    /\ UNCHANGED <<analyzed, checks, patchVersion, verifiedVersion, checksId, approved, pin, record>>

(* verify writes a new checks.json. Its "created" time changes, so checks_sha256 changes every time.
   verify does not delete verify/evaluation.json. *)
Verify == /\ phase = "improve"
          /\ checksId < MaxVerify
          /\ checks' \in Outcomes
          /\ verifiedVersion' = patchVersion
          /\ checksId' = checksId + 1
          /\ phase' = "verified"
          /\ approved' = FALSE
          /\ UNCHANGED <<analyzed, rounds, patchVersion, pin, record>>

(* improve makes a new patch, or someone edits verify/merged.patch after verify. *)
ChangePatch == /\ phase \in {"improve", "verified"}
               /\ patchVersion < MaxPatch
               /\ patchVersion' = patchVersion + 1
               /\ UNCHANGED <<phase, analyzed, rounds, checks, verifiedVersion, checksId, approved, pin, record>>

(* cross_review.py gate. It also compares patch_sha256 in checks.json with the current merged.patch. *)
GateOK == IF LegacyGate THEN LegacyChecks \subseteq checks
          ELSE /\ RequiredChecks \subseteq checks
               /\ patchVersion = verifiedVersion
               /\ Coverage(analyzed) = 1..30

(* The caller fixes the binding before the evaluator starts. *)
Pin == /\ phase = "verified"
       /\ pin' = [on |-> TRUE, patch |-> verifiedVersion, checks |-> checksId]
       /\ UNCHANGED <<phase, analyzed, rounds, checks, patchVersion, verifiedVersion, checksId, approved, record>>

(* cross_review.py record-evaluation. It deletes the old record first. It writes a new record
   only when the gate passes and the binding matches the current checks.json.
   check_verdict.validate rejects pass while a mechanical check fails. *)
RecordEvaluation ==
    /\ phase = "verified"
    /\ pin.on
    /\ IF GateOK /\ pin.patch = verifiedVersion /\ pin.checks = checksId
       THEN record' \in {[verdict |-> v, patch |-> pin.patch, checks |-> pin.checks] :
                         v \in IF RequiredChecks \subseteq checks THEN Verdicts ELSE Verdicts \ {"pass"}}
       ELSE record' = NoRecord
    /\ UNCHANGED <<phase, analyzed, rounds, checks, patchVersion, verifiedVersion, checksId, approved, pin>>

(* The person runs apply with --approve. *)
Approve == /\ phase = "verified"
           /\ ~approved
           /\ approved' = TRUE
           /\ UNCHANGED <<phase, analyzed, rounds, checks, patchVersion, verifiedVersion, checksId, pin, record>>

(* evaluation_ok in cross_review.py. *)
EvaluationOK ==
    \/ /\ ApplyPolicy = "bound"
       /\ record.verdict = "pass"
       /\ record.patch = patchVersion
       /\ record.patch = verifiedVersion
       /\ record.checks = checksId
    \/ /\ ApplyPolicy = "stale"
       /\ record.verdict = "pass"
    \/ ApplyPolicy = "unevaluated"

Apply == /\ phase = "verified"
         /\ approved
         /\ GateOK
         /\ \/ LegacyGate
            \/ EvaluationOK
         /\ phase' = "applied"
         /\ UNCHANGED <<analyzed, rounds, checks, patchVersion, verifiedVersion, checksId, approved, pin, record>>

(* The caller goes back to improve after a failed gate, after needs_work,
   or when it wants another round. *)
Retry == /\ phase = "verified"
         /\ rounds < 3
         /\ phase' = "improve"
         /\ rounds' = rounds + 1
         /\ approved' = FALSE
         /\ UNCHANGED <<analyzed, checks, patchVersion, verifiedVersion, checksId, pin, record>>

(* No more rounds, or blocked: wait for the person. *)
Stop == /\ phase = "verified"
        /\ \/ rounds = 3
           \/ record.verdict = "blocked"
        /\ phase' = "stopped"
        /\ UNCHANGED <<analyzed, rounds, checks, patchVersion, verifiedVersion, checksId, approved, pin, record>>

Next == ResetDone \/ (\E g \in Groups : Analyze(g)) \/ BeginImprovement \/ Verify
        \/ ChangePatch \/ Pin \/ RecordEvaluation \/ Approve \/ Apply \/ Retry \/ Stop

Spec == Init /\ [][Next]_vars

TypeOK == /\ phase \in {"reset", "analysis", "improve", "verified", "applied", "stopped"}
          /\ analyzed \subseteq Groups
          /\ rounds \in 0..3
          /\ checks \subseteq RequiredChecks
          /\ patchVersion \in Patches
          /\ verifiedVersion \in Patches
          /\ checksId \in ChecksIds
          /\ approved \in BOOLEAN
          /\ pin \in Pins
          /\ record \in Records
          /\ ApplyPolicy \in {"bound", "stale", "unevaluated"}

AnalysisBeforeImprovement == (phase \in {"improve", "verified", "applied", "stopped"})
                            => (Coverage(analyzed) = 1..30 /\ rounds > 0)

(* The applied patch passed every mechanical check and the person approved it. *)
SafeApply == (phase = "applied") =>
    /\ analyzed = Groups
    /\ FourConditions \subseteq checks
    /\ RequiredChecks \subseteq checks
    /\ patchVersion = verifiedVersion
    /\ approved

(* Never apply without a pass from the evaluator. *)
NoUnevaluatedApply == (phase = "applied") => record.verdict = "pass"

(* Never reuse a pass that judged another patch or another verification. *)
NoStalePassApply == (phase = "applied" /\ record.verdict = "pass") =>
    /\ record.patch = patchVersion
    /\ record.patch = verifiedVersion
    /\ record.checks = checksId

=============================================================================
