--------------------------- MODULE HistoryRecovery ---------------------------
EXTENDS Naturals, FiniteSets

CONSTANT Legacy
Local == 1..4
VARIABLES remote, checkpoint, recovering
vars == <<remote,checkpoint,recovering>>

Init == /\ remote = Local /\ checkpoint = 4 /\ recovering = FALSE
Restore(n) == /\ ~recovering /\ n \in 0..3 /\ remote' = 1..n /\ recovering' = TRUE
             /\ UNCHANGED checkpoint
Sync == /\ recovering
        /\ remote' = IF Legacy THEN remote \cup {r \in Local : r > checkpoint-1} ELSE remote \cup Local
        /\ checkpoint' = 4 /\ recovering' = FALSE
Next == (\E n \in 0..3 : Restore(n)) \/ Sync
Spec == Init /\ [][Next]_vars
TypeOK == /\ remote \subseteq Local /\ checkpoint \in 0..4 /\ recovering \in BOOLEAN
Recovered == ~recovering => Local \subseteq remote
=============================================================================
