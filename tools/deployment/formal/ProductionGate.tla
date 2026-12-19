--------------------------- MODULE ProductionGate ---------------------------
EXTENDS Naturals, FiniteSets

CONSTANT Legacy

Keys == {"account", "database", "token"}
Stages == {"idle", "identity", "writing", "configured"}
Jobs == {"idle", "started", "migrated", "published", "protected", "monitored", "complete"}

VARIABLES accountOK, resourceOK, setup, generation, secrets, enabled, job, denialOK, domainOK, accessOK, adminReady
vars == <<accountOK, resourceOK, setup, generation, secrets, enabled, job, denialOK, domainOK, accessOK, adminReady>>

Init == /\ accountOK = FALSE /\ resourceOK = FALSE
        /\ setup = "idle" /\ generation = 0 /\ secrets = [k \in Keys |-> 0]
        /\ enabled = FALSE /\ job = "idle" /\ denialOK = FALSE
        /\ domainOK = FALSE /\ accessOK = FALSE /\ adminReady = FALSE

ChooseAccount(ok) == /\ setup = "idle" /\ job = "idle" /\ generation = 0
                     /\ accountOK' = ok
                     /\ UNCHANGED <<resourceOK,setup,generation,secrets,enabled,job,denialOK,domainOK,accessOK,adminReady>>

BeginSetup == /\ setup \in {"idle", "configured"} /\ generation < 2
              /\ IF Legacy THEN TRUE ELSE accountOK /\ ~enabled /\ job = "idle"
              /\ setup' = "identity" /\ generation' = generation + 1 /\ resourceOK' = FALSE
              /\ UNCHANGED <<accountOK,secrets,enabled,job,denialOK,domainOK,accessOK,adminReady>>

IdentifyResources(ok) == /\ setup = "identity"
                         /\ (Legacy \/ ok)
                         /\ resourceOK' = ok /\ setup' = "writing"
                         /\ UNCHANGED <<accountOK,generation,secrets,enabled,job,denialOK,domainOK,accessOK,adminReady>>

WriteSecret(k) == /\ setup = "writing" /\ secrets[k] # generation
                  /\ secrets' = [secrets EXCEPT ![k] = generation]
                  /\ UNCHANGED <<accountOK,resourceOK,setup,generation,enabled,job,denialOK,domainOK,accessOK,adminReady>>

AllSecrets == \A k \in Keys : secrets[k] = generation

FinishSetup == /\ setup = "writing" /\ AllSecrets
               /\ setup' = "configured" /\ enabled' = TRUE
               /\ UNCHANGED <<accountOK,resourceOK,generation,secrets,job,denialOK,domainOK,accessOK,adminReady>>

Pause == /\ enabled
         /\ enabled' = FALSE
         /\ UNCHANGED <<accountOK,resourceOK,setup,generation,secrets,job,denialOK,domainOK,accessOK,adminReady>>

StartDeploy == /\ enabled /\ job = "idle"
               /\ IF Legacy THEN TRUE ELSE setup = "configured" /\ accountOK /\ resourceOK /\ AllSecrets
               /\ job' = "started" /\ denialOK' = FALSE /\ adminReady' = FALSE /\ accessOK' = FALSE
               /\ UNCHANGED <<accountOK,resourceOK,setup,generation,secrets,enabled,domainOK>>

Advance(from,to) == /\ job = from /\ job' = to
                    /\ UNCHANGED <<accountOK,resourceOK,setup,generation,secrets,enabled,denialOK,domainOK,accessOK,adminReady>>

CheckDenial(ok) == /\ job = "published" /\ (Legacy \/ ok)
                   /\ denialOK' = ok /\ job' = "protected"
                   /\ UNCHANGED <<accountOK,resourceOK,setup,generation,secrets,enabled,domainOK,accessOK,adminReady>>

Complete == /\ job = "monitored" /\ job' = "complete"
            /\ UNCHANGED <<accountOK,resourceOK,setup,generation,secrets,enabled,denialOK,domainOK,accessOK,adminReady>>

EndJob == /\ job # "idle" /\ job' = "idle" /\ adminReady' = FALSE
          /\ UNCHANGED <<accountOK,resourceOK,setup,generation,secrets,enabled,denialOK,domainOK,accessOK>>

ConnectDomain == /\ job = "complete" /\ ~domainOK /\ domainOK' = TRUE
                 /\ UNCHANGED <<accountOK,resourceOK,setup,generation,secrets,enabled,job,denialOK,accessOK,adminReady>>

VerifyAdmin == /\ job = "complete" /\ domainOK /\ ~accessOK /\ accessOK' = TRUE
               /\ UNCHANGED <<accountOK,resourceOK,setup,generation,secrets,enabled,job,denialOK,domainOK,adminReady>>

ClaimAdminReady == /\ job = "complete" /\ ~adminReady /\ (Legacy \/ (domainOK /\ accessOK /\ resourceOK))
                   /\ adminReady' = TRUE
                   /\ UNCHANGED <<accountOK,resourceOK,setup,generation,secrets,enabled,job,denialOK,domainOK,accessOK>>

Next == (\E ok \in BOOLEAN : ChooseAccount(ok)) \/ BeginSetup \/ (\E ok \in BOOLEAN : IdentifyResources(ok))
        \/ (\E k \in Keys : WriteSecret(k)) \/ FinishSetup \/ Pause \/ StartDeploy
        \/ Advance("started","migrated") \/ Advance("migrated","published")
        \/ (\E ok \in BOOLEAN : CheckDenial(ok)) \/ Advance("protected","monitored") \/ Complete \/ EndJob
        \/ ConnectDomain \/ VerifyAdmin \/ ClaimAdminReady

Spec == Init /\ [][Next]_vars

TypeOK == /\ accountOK \in BOOLEAN /\ resourceOK \in BOOLEAN /\ setup \in Stages
          /\ generation \in 0..2 /\ secrets \in [Keys -> 0..2]
          /\ enabled \in BOOLEAN /\ job \in Jobs /\ denialOK \in BOOLEAN
          /\ domainOK \in BOOLEAN /\ accessOK \in BOOLEAN /\ adminReady \in BOOLEAN

SafeProvision == setup = "writing" => (accountOK /\ resourceOK /\ ~enabled /\ job = "idle")
SafeDeploy == job # "idle" => (accountOK /\ resourceOK /\ AllSecrets /\ setup = "configured")
SafeComplete == job = "complete" => denialOK
SafeAdmin == adminReady => (job = "complete" /\ domainOK /\ accessOK /\ resourceOK)
=============================================================================
