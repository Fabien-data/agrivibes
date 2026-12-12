# Architecture of the extended AgriVibe

The baseline agent team, with the three extension cases marked: **Ask First** (case 5), **Safety Net** (case 3)
and the Sinhala **Language Layer** (case 7). Green boxes are new. Grey boxes are unchanged from the baseline.

```mermaid
flowchart TB
    F([Farmer]) -->|question| UI[Gradio frontend :7860<br/>the only public service]
    UI -->|HTTP POST /chat| CS[ChatService]

    subgraph Backend[Backend: FastAPI, one worker]
        CS -->|message| TIN{{Detect language,<br/>Sinhala to English<br/>case 7}}
        TIN -->|always English| PA{{PromptAttackCheck<br/>case 3}}
        PA -->|attack: polite refusal| CS
        PA --> MOD{{InputModeration}}
        MOD --> PII{{PIIMiddleware<br/>NIC case 3, phone}}
        PII --> ORC[Orchestrator agent]
        ORC <--> MEM[(Central memory<br/>requirements, findings, saved field<br/>in memory)]
        ORC -->|ask_farmer| AF{{AskFirst rules<br/>case 5}}
        AF -->|question allowed:<br/>status needs_clarification| CS
        AF -->|refused: reason back to the model| ORC
        ORC -->|ask_weather_agent| WX[Weather Agent]
        ORC -->|ask_farm_context_agent| FC[Farm Context Agent]
        ORC -->|ask_knowledge_agent| KN[Agri Knowledge Agent<br/>FieldOracle]
        ORC -->|ask_advisory_agent| ADV[Advisory Agent<br/>+ DoseRangeCheck]
        WX & FC --> TF{{ToolOutputFence}}
        KN --> DF{{DocumentFence<br/>case 3}}
        CS -->|reply, after redact_pii<br/>case 3| TOUT{{English to Sinhala,<br/>number check<br/>case 7}}
        TOUT -->|Sinhala, or English<br/>when the check fails| UI
    end

    TF -->|MCP| FS[FieldSat MCP server]
    FS --> OM[Open-Meteo]
    FS --> COP[Copernicus Sentinel-2]
    DF -->|search + rerank| PC[(Pinecone index)]
    Backend -.traces, masked by redact_pii.-> LF[(Langfuse)]
    Backend -.log lines, redact_logs.-> LOG[(Container logs)]

    classDef ext fill:#e6f4ea,stroke:#1e7a34,color:#000
    classDef base fill:#f2f2f2,stroke:#888,color:#000
    class PA,PII,AF,DF,TIN,TOUT ext
    class MOD,ORC,MEM,WX,FC,KN,ADV,TF,FS,OM,COP,PC,LF,LOG,UI,CS base
```

## One turn, with all three extensions

1. The frontend sends the farmer's message, `user_id` and `thread_id` to `POST /chat`.
2. **Language Layer:** `ChatService` detects the language. A message with Sinhala letters has its NIC and phone
   numbers hidden and is translated to English. If a number changed on the way, no agent runs and the farmer is
   asked to try again. An English message skips this step.
3. **Safety Net:** `PromptAttackCheck` refuses an attempt to override or read out the instructions,
   before any model runs. Moderation then checks for harmful content. `PIIMiddleware` hides NIC and phone
   numbers before the orchestrator's model sees the message.
4. The orchestrator reads the conversation, the farmer's saved field and today's date.
5. **Ask First:** if a detail the question needs is missing (decision: field and problem; field state:
   field; knowledge: nothing), it calls `ask_farmer`. The `AskFirst` rules refuse a question about a known
   field, a third question in a row, or two questions at once. An allowed question ends the turn with
   `status: "needs_clarification"`, and the farmer replies on the same `thread_id`.
6. Otherwise it saves the requirements and calls the specialists, as in the baseline.
   **Safety Net:** FieldOracle's passages pass through `DocumentFence`, as FieldSat's output passes
   through `ToolOutputFence`.
7. **Language Layer:** in a Sinhala conversation the answer is translated back. If a number, field ID or month was
   lost, changed or added, the farmer gets the English answer with a short Sinhala note.
8. `ChatService` returns the answer, `status`, `language`, `tools_called`, `requirements`, `findings` and
   `guardrails`, with NIC and phone numbers redacted. Langfuse gets the same trace, masked, with both
   translation calls in it.

## Deployed

```mermaid
flowchart LR
    Internet([Internet]) -->|HTTPS :443<br/>agrivibe.markui.lk| NGX
    Admin([Admin]) -->|:22 SSH, keys only| VM
    subgraph VM[Virtual server]
        NGX[nginx<br/>TLS, 300 s timeout] -->|127.0.0.1:7860| FE
        subgraph Compose[Docker Compose network]
            FE[frontend] -->|http://backend:8000| BE[backend]
            BE -->|http://fieldsat:8001/mcp| FSAT[fieldsat]
        end
    end
    BE --> OpenAI & Pinecone & Langfuse
    FSAT --> Copernicus & OpenMeteo[Open-Meteo]
```

nginx is the only way in. The frontend is published on the server's loopback interface only, and the
backend and FieldSat are not published at all: they are reachable only inside the Compose network.
The server also hosts another site, so every container has a memory cap and rotated logs. Secrets live
in a `.env` file on the server, never in the repository or an image. See `docs/deployment.md`.
