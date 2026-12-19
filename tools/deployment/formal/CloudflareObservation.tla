------------------------ MODULE CloudflareObservation ------------------------
EXTENDS Naturals, FiniteSets

(* 1ソース・JST 2日分。観測日時とD1更新順序は別の値とし、
   各日の失敗(0)と正常(1,2は内容のダイジェスト)を探索する。
   D1観測と内容保存は同じトランザクションとして扱う。
   Macの原本・差分・成功状態の保存とcursor確定を別段階とし、
   各段階間の停止を探索する。D1更新順序は一意かつ単調と仮定する。 *)
CONSTANT Fault
Days == 1..2
Digests == 1..2
Revisions == 0..3
NoObservation == [day |-> 0, at |-> 0, revision |-> 0, digest |-> 0,
                  origin |-> "none", category |-> "none"]
ObservationType == [day:0..2, at:0..4, revision:Revisions, digest:0..2,
                    origin:{"none", "D1", "Mac"}, category:{"none", "official", "private"}]
ChangeType == [at:1..4, before:0..2, after:Digests]
DecisionType == [change:ChangeType, result:{"verified", "not-applicable"}]
RemoteRecord(day, revision, digest, category) ==
    [day |-> day, at |-> 2*day-1, revision |-> revision, digest |-> digest,
     origin |-> "D1", category |-> category]
LocalRecord(digest) == [day |-> 2, at |-> 4, revision |-> 0, digest |-> digest,
                        origin |-> "Mac", category |-> "official"]
BodyOf(o) == [digest |-> o.digest, category |-> o.category]
ChangeOf(previous, o) == [at |-> o.at, before |-> previous.digest, after |-> o.digest]

VARIABLES cloud, bodies, accepted, revision, archive, history, baseline, changes, decisions, decided,
          cursor, phase, buffer, published
vars == <<cloud,bodies,accepted,revision,archive,history,baseline,changes,decisions,decided,
          cursor,phase,buffer,published>>

(* accepted・decidedは検証用の履歴。原本・判断が消えた場合も比較できる。 *)
CloudRecords == {cloud[d] : d \in Days} \ {NoObservation}
HistoryRecords == {entry.observation : entry \in history}
SuccessfulHistory == {o \in HistoryRecords : o.digest \in Digests}
Pending == {o \in CloudRecords : o.revision > cursor}

Init == /\ cloud = [d \in Days |-> NoObservation]
        /\ bodies = {} /\ accepted = {} /\ revision = 0
        /\ archive = {} /\ history = {} /\ baseline = NoObservation /\ changes = {}
        /\ decisions = {} /\ decided = {} /\ cursor = 0
        /\ phase = "offline" /\ buffer = NoObservation /\ published = {}

CloudWrite(day, content, category) ==
    /\ revision < 3
    /\ category = "official" \/ Fault = "private-upload"
    /\ cloud[day].digest = 0 \/ (Fault = "lost-success" /\ content = 0)
    /\ LET item == RemoteRecord(day, revision+1, content, category)
       IN /\ cloud' = [cloud EXCEPT ![day] = item]
          /\ revision' = item.revision
          /\ bodies' = IF content \in Digests /\ Fault # "missing-body"
                       THEN bodies \cup {BodyOf(item)} ELSE bodies
          /\ accepted' = IF content \in Digests THEN accepted \cup {item} ELSE accepted
    /\ UNCHANGED <<archive,history,baseline,changes,decisions,decided,cursor,phase,buffer,published>>

Wake == /\ phase = "offline" /\ phase' = "idle"
        /\ UNCHANGED <<cloud,bodies,accepted,revision,archive,history,baseline,changes,decisions,decided,cursor,buffer,published>>

Sleep == /\ phase # "offline" /\ phase' = "offline" /\ buffer' = NoObservation
         /\ UNCHANGED <<cloud,bodies,accepted,revision,archive,history,baseline,changes,decisions,decided,cursor,published>>

Read == /\ phase = "idle"
        /\ \E item \in Pending:
                /\ \A other \in Pending : item.revision <= other.revision
                /\ buffer' = item
        /\ phase' = "read"
        /\ UNCHANGED <<cloud,bodies,accepted,revision,archive,history,baseline,changes,decisions,decided,cursor,published>>

IsNewer(item) == item.digest \in Digests /\ item.at > baseline.at
UseBaseline(item) == IsNewer(item) \/ (Fault = "stale-baseline" /\ item.digest \in Digests)
AddChanges(item) == IF UseBaseline(item) /\ baseline.digest # item.digest
                    THEN changes \cup {ChangeOf(baseline,item)} ELSE changes

Archive == /\ phase = "read"
           /\ buffer.digest = 0 \/ BodyOf(buffer) \in bodies
           /\ archive' = archive \cup {buffer}
           /\ phase' = "archived"
           /\ UNCHANGED <<cloud,bodies,accepted,revision,history,baseline,changes,decisions,decided,cursor,buffer,published>>

PrepareChanges == /\ phase = "archived"
                  /\ changes' = AddChanges(buffer) /\ phase' = "prepared"
                  /\ UNCHANGED <<cloud,bodies,accepted,revision,archive,history,baseline,decisions,decided,cursor,buffer,published>>

(* 古い正常記録も永続化するが現行基準・差分・判断を後退させない。
   同じ内容は観測日時のみ更新し、cursor確定前の再取込でも件数は増えない。 *)
Save(item) ==
    LET known == item \in HistoryRecords
        occurrence == IF known /\ Fault = "duplicate" THEN 2 ELSE 1
    IN /\ history' = history \cup {[observation |-> item, copy |-> occurrence]}
       /\ baseline' = IF UseBaseline(item) THEN item ELSE baseline
       /\ changes' = AddChanges(item)
       /\ decisions' = IF Fault = "decision-reset" THEN {} ELSE decisions
       /\ published' = IF Fault = "private-export" THEN published \cup {item} ELSE published

Persist == /\ phase = "prepared"
           /\ Save(buffer)
           /\ phase' = "persisted"
           /\ UNCHANGED <<cloud,bodies,accepted,revision,archive,decided,cursor,buffer>>

Commit == /\ phase = "persisted" \/ (Fault = "early-cursor" /\ phase = "read")
          /\ cursor' = buffer.revision /\ phase' = "idle" /\ buffer' = NoObservation
          /\ UNCHANGED <<cloud,bodies,accepted,revision,archive,history,baseline,changes,decisions,decided,published>>

DirectCapture(digest) ==
    /\ phase = "idle" /\ ~\E item \in HistoryRecords : item.origin = "Mac"
    /\ archive' = archive \cup {LocalRecord(digest)}
    /\ Save(LocalRecord(digest))
    /\ UNCHANGED <<cloud,bodies,accepted,revision,decided,cursor,phase,buffer>>

Decide(change, result) ==
    /\ phase = "idle" /\ change \in changes /\ ~\E item \in decisions : item.change = change
    /\ LET entry == [change |-> change, result |-> result]
       IN /\ decisions' = decisions \cup {entry} /\ decided' = decided \cup {entry}
    /\ UNCHANGED <<cloud,bodies,accepted,revision,archive,history,baseline,changes,cursor,phase,buffer,published>>

Next == (\E day \in Days, digest \in 0..2, category \in {"official", "private"} : CloudWrite(day,digest,category))
        \/ Wake \/ Sleep \/ Read \/ Archive \/ PrepareChanges \/ Persist \/ Commit
        \/ (\E digest \in Digests : DirectCapture(digest))
        \/ (\E change \in changes, result \in {"verified", "not-applicable"} : Decide(change,result))

Spec == Init /\ [][Next]_vars

TypeOK == /\ cloud \in [Days -> ObservationType] /\ revision \in Revisions
          /\ bodies \subseteq [digest:Digests, category:{"official", "private"}]
          /\ accepted \subseteq ObservationType /\ cursor \in Revisions
          /\ archive \subseteq ObservationType
          /\ history \subseteq [observation:ObservationType, copy:1..2]
          /\ baseline \in ObservationType /\ changes \subseteq ChangeType
          /\ decisions \subseteq DecisionType /\ decided \subseteq DecisionType
          /\ phase \in {"offline", "idle", "read", "archived", "prepared", "persisted"} /\ buffer \in ObservationType
          /\ published \subseteq ObservationType

SuccessRetained == accepted \subseteq CloudRecords
BodiesAvailable == \A item \in accepted : BodyOf(item) \in bodies
CursorDurable == /\ {item \in CloudRecords : item.revision <= cursor} \subseteq HistoryRecords
                 /\ HistoryRecords \subseteq archive
NoDuplicateHistory == Cardinality(history) = Cardinality(HistoryRecords)
NewestBaseline == IF SuccessfulHistory = {} THEN baseline = NoObservation
                  ELSE baseline \in SuccessfulHistory /\ \A item \in SuccessfulHistory : item.at <= baseline.at
DecisionsPreserved == decisions = decided /\ \A item \in decisions : item.change \in changes
OfficialOnly == /\ \A item \in CloudRecords \cup archive : item.category = "official"
                /\ \A body \in bodies : body.category = "official"
PrivateOnly == published = {}

(* cursor確定前に同じ観測を読み直した場合、永続状態への副作用はない。 *)
ReplayStable == [][(phase \in {"read", "archived", "prepared"} /\ buffer \in HistoryRecords
                    /\ phase' \in {"archived", "prepared", "persisted"})
                   => UNCHANGED <<archive,history,baseline,changes,decisions,published>>]_vars
CursorForward == [][cursor' >= cursor]_vars
HistoryPreserved == [][archive \subseteq archive' /\ history \subseteq history'
                        /\ changes \subseteq changes' /\ bodies \subseteq bodies']_vars
SameDigestNoChange == [][(phase \in {"archived", "prepared"} /\ phase' \in {"prepared", "persisted"}
                          /\ buffer.digest \in Digests
                          /\ baseline.digest = buffer.digest) => UNCHANGED changes]_vars
=============================================================================
