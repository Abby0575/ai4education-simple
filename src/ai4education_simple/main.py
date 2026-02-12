# src/ai4education_simple/main.py
import sys
from typing import Any, Dict, Optional

import json
import os
import time

from dotenv import load_dotenv
from jsonschema import validate, ValidationError

from openai import OpenAI

def build_ctx_from_cli(argv: Optional[list[str]] = None) -> Dict[str, Any]:
    """
    Read mode + problem from CLI and store into ctx['input'].

    Expected:
      argv[0] = program name
      argv[1] = mode: manual | auto
      argv[2] = problem string
    """
    if argv is None:
        argv = sys.argv

    if len(argv) < 3:
        print('Usage: python -m ai4education_simple.main [manual|auto] "Problem"')
        print('Example: python -m ai4education_simple.main auto "Compute 3/4 - 2/5"')
        raise SystemExit(2)

    mode = argv[1].strip().lower()
    problem = argv[2].strip()

    ctx: Dict[str, Any] = {
        "input": {
            "mode": mode,
            "problem": problem,
        }
    }
    return ctx


class LLMClient:
    def __init__(self, api_key: str, base_url: str | None, model: str):
        self.model = model
        self.client = OpenAI(api_key=api_key, base_url=base_url) if base_url else OpenAI(api_key=api_key)

    def chat(self, messages: list[dict[str, str]]) -> str:
        resp = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=0.2,
        )
        content = resp.choices[0].message.content
        if not content:
            raise RuntimeError("Empty response from model")
        return content


def load_llm_from_env() -> LLMClient:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Missing OPENAI_API_KEY in environment/.env")

    base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
    return LLMClient(api_key=api_key, base_url=base_url, model=model)



def node_route(ctx: Dict[str, Any]) -> None:
    """
    Validate ctx['input']['mode'] and write routing decision to ctx['route'].
    """
    mode = ctx.get("input", {}).get("mode")

    allowed = {"manual", "auto"}
    if mode not in allowed:
        raise ValueError(f"Invalid mode: {mode!r}. Allowed: {sorted(allowed)}")

    ctx["route"] = {
        "mode": mode,
        "needs_planner": (mode == "auto"),
    }


def node_manual_specs(ctx: Dict[str, Any]) -> None:
    """
    Fill ctx['plan']['agent_specs'] for manual mode.
    This node does NOT call LLM. It only defines which agents we want.
    """
    # Ensure plan section exists
    ctx.setdefault("plan", {})

    ctx["plan"]["agent_specs"] = [
        {
            "agent_id": "tutor_1",
            "role": "tutor",
            "skills": ["fractions", "subtraction", "common denominator"],
            "instruction": "Explain step by step and give the final answer.",
        },
        {
            "agent_id": "checker_1",
            "role": "checker",
            "skills": ["arithmetic verification", "fractions"],
            "instruction": "Verify the tutor's final answer and correct if needed.",
        },
    ]



def fake_run_one_agent(spec: Dict[str, Any], problem: str) -> Dict[str, Any]:
    role = spec.get("role", "").lower()

    if role == "tutor":
        return {
            "explanation": f"[FAKE tutor] I will explain how to solve: {problem}",
            "final_answer": "[FAKE answer]",
            "skills_used": spec.get("skills", []),
        }

    if role == "checker":
        return {
            "is_correct": True,
            "correct_answer": "[FAKE answer]",
            "notes": f"[FAKE checker] Looks correct for: {problem}",
            "skills_used": spec.get("skills", []),
        }

    # default (unknown role)
    return {
        "message": f"[FAKE {role}] processed",
        "skills_used": spec.get("skills", []),
    }


def node_run_agents(ctx: Dict[str, Any]) -> None:
    """
    Execute agents listed in ctx['plan']['agent_specs'] using real LLM + schema validation.
    """
    problem = ctx["input"]["problem"]
    specs = ctx.get("plan", {}).get("agent_specs", [])

    ctx.setdefault("run", {})
    ctx["run"]["agent_results"] = []

    llm = load_llm_from_env()
    runner = RuntimeAgent(llm=llm, max_retries=2)

    for spec in specs:
        out = runner.run(spec=spec, problem=problem)
        ctx["run"]["agent_results"].append(
            {
                "agent_id": spec.get("agent_id"),
                "role": spec.get("role"),
                "output": out,
            }
        )



def node_aggregate(ctx: Dict[str, Any]) -> None:
    problem = ctx["input"]["problem"]
    results = ctx.get("run", {}).get("agent_results", [])

    tutor_out = None
    checker_out = None

    for r in results:
        role = (r.get("role") or "").lower()
        if role == "tutor" and tutor_out is None:
            tutor_out = r.get("output")
        if role == "checker" and checker_out is None:
            checker_out = r.get("output")

    tutor_answer = None
    if isinstance(tutor_out, dict):
        tutor_answer = tutor_out.get("final_answer")

    checker_answer = None
    notes = None
    if isinstance(checker_out, dict):
        checker_answer = checker_out.get("correct_answer")
        notes = checker_out.get("notes")

    # Choose final answer: prefer checker
    final_answer = checker_answer or tutor_answer

    # Compute verdict robustly:
    # If we have both, verdict = (tutor_answer == checker_answer)
    verdict = None
    if tutor_answer is not None and checker_answer is not None:
        verdict = (tutor_answer.strip() == checker_answer.strip())

    ctx["final"] = {
        "problem": problem,
        "agents": results,
        "verdict": verdict,
        "final_answer": final_answer,
        "notes": notes,
    }


def tutor_schema() -> Dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "explanation": {"type": "string"},
            "final_answer": {"type": "string"},
            "skills_used": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["explanation", "final_answer", "skills_used"],
    }


def checker_schema() -> Dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "correct_answer": {"type": "string"},
            "notes": {"type": "string"},
            "skills_used": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["correct_answer", "notes", "skills_used"],
    }


def planner_schema() -> Dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "agents": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "agent_id": {"type": "string"},
                        "role": {"type": "string"},
                        "instruction": {"type": "string"},
                        "skills": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["agent_id", "role", "instruction", "skills"],
                },
            }
        },
        "required": ["agents"],
    }

def node_plan_specs(ctx: Dict[str, Any]) -> None:
    """
    Auto mode: call a planner agent to decide which agents to create.
    Writes ctx['plan']['agent_specs'].
    """
    ctx.setdefault("plan", {})

    problem = ctx["input"]["problem"]

    llm = load_llm_from_env()
    planner = RuntimeAgent(llm=llm, max_retries=2)

    planner_spec = {
        "agent_id": "planner_1",
        "role": "planner",
        "instruction": (
            "Design a small team of agents to solve the user's problem.\n"
            "Include at least a tutor and a checker.\n"
            "Return ONLY JSON matching the schema."
        ),
        "skills": ["task decomposition", "agent design"],
        "output_schema": planner_schema(),
    }

    plan_out = planner.run(spec=planner_spec, problem=problem)

    # Convert planner output -> agent_specs (store raw planner output too for debugging)
    ctx["plan"]["planner_output"] = plan_out
    ctx["plan"]["agent_specs"] = plan_out["agents"]


class RuntimeAgent:
    def __init__(self, llm: LLMClient, max_retries: int = 2):
        self.llm = llm
        self.max_retries = max_retries

    def run(self, spec: Dict[str, Any], problem: str) -> Dict[str, Any]:
        role = (spec.get("role") or "").strip()
        instruction = (spec.get("instruction") or "").strip()
        skills = spec.get("skills") or []

        schema = spec.get("output_schema")

        if schema is None:
                kind = role_kind(role)
                if kind == "tutor_like":
                        schema = tutor_schema()
                elif kind == "checker_like":
                        schema = checker_schema()
                else:
                        schema = generic_schema()



        system_prompt = self._build_system_prompt(role, instruction, skills, schema)

        messages: list[dict[str, str]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": problem},
        ]

        last_error: Exception | None = None

        for _attempt in range(self.max_retries + 1):
            raw = self.llm.chat(messages)
            try:
                data = json.loads(raw)
                validate(instance=data, schema=schema)
                return data
            except (json.JSONDecodeError, ValidationError) as e:
                last_error = e
                messages.append(
                    {
                        "role": "system",
                        "content": self._retry_prompt(e),
                    }
                )
                time.sleep(0.2)

        raise RuntimeError(f"Agent failed after retries. Last error: {last_error}")

    def _build_system_prompt(
        self,
        role: str,
        instruction: str,
        skills: list[str],
        schema: Dict[str, Any],
    ) -> str:
        schema_text = json.dumps(schema, indent=2)
        skills_text = ", ".join(skills) if skills else "(none)"

        # 小增强：避免 checker “乱填 is_correct”
        consistency_rule = ""
        if role.lower() == "checker":
                consistency_rule = (
                        '- Set verdict="correct" ONLY if the tutor final_answer matches correct_answer.\n'
                        '- Otherwise set verdict="incorrect".\n'
                        "- correct_answer must always be the mathematically correct answer.\n"
                )


        return f"""
You are an AI agent.

Role: {role}

Instruction:
{instruction}

Skills:
{skills_text}

You MUST output ONLY a valid JSON object that strictly follows this JSON Schema:
{schema_text}

Rules:
- Output ONLY JSON. No markdown. No extra text.
- Include ALL required fields.
- Use correct types.
{consistency_rule}
""".strip()

    def _retry_prompt(self, error: Exception) -> str:
        return f"""
Your previous output was invalid JSON or did not match the schema.

Error:
{error}

Try again. Output ONLY valid JSON that strictly matches the schema.
No markdown. No extra text.
""".strip()


def extract_candidate_answer(messages: list[Dict[str, Any]]) -> str | None:
    """
    Extract a candidate answer from a round by majority vote.
    Votes:
      - checker_like -> output['correct_answer']
      - tutor_like   -> output['final_answer']
      - generic      -> output['proposed_answer']
    Return the most frequent non-empty answer; tie -> prefer checker_like.
    """
    def norm(s: str) -> str:
        return s.strip()

    votes: list[tuple[str, str]] = []  # (kind, answer)

    for m in messages:
        role = (m.get("role") or "").lower()
        out = m.get("output") or {}
        if not isinstance(out, dict):
            continue

        k = role_kind(role)

        ans = None
        if k == "checker_like":
            ans = out.get("correct_answer")
        elif k == "tutor_like":
            ans = out.get("final_answer")
        else:
            ans = out.get("proposed_answer")

        if isinstance(ans, str) and ans.strip():
            votes.append((k, norm(ans)))

    if not votes:
        return None

    # count frequencies
    freq: Dict[str, int] = {}
    for _k, a in votes:
        freq[a] = freq.get(a, 0) + 1

    max_count = max(freq.values())
    candidates = [a for a, c in freq.items() if c == max_count]

    if len(candidates) == 1:
        return candidates[0]

    # tie-break: prefer checker_like answer among candidates
    for k, a in votes:
        if k == "checker_like" and a in candidates:
            return a

    return candidates[0]



def build_agent_input(problem: str, conversation: list[Dict[str, Any]], role: str) -> str:
    """
    Build the textual input for an agent, including shared conversation context.
    Keep it simple + bounded for now.
    """
    # take last ~6 messages to avoid huge prompt
    tail = conversation[-6:]
    transcript_lines = []
    for m in tail:
        r = m.get("role")
        out = m.get("output")
        transcript_lines.append(f"{r}: {json.dumps(out, ensure_ascii=False)}")

    transcript = "\n".join(transcript_lines) if transcript_lines else "(no prior messages)"

    return (
        f"Problem:\n{problem}\n\n"
        f"Shared conversation so far:\n{transcript}\n\n"
        f"Your role: {role}\n"
        "Continue the collaboration. Output ONLY JSON."
    )


def node_conversation_loop(ctx: Dict[str, Any], max_rounds: int = 10, stable_rounds: int = 2) -> None:
    """
    Multi-agent, multi-round discussion.
    Exit rules (system-controlled):
      - Stop if rounds reach max_rounds
      - Stop if candidate answer is stable for 'stable_rounds' consecutive rounds
        (e.g., stable_rounds=2 means last 2 rounds candidate answers equal)
    Writes:
      - ctx['conversation']: full log (all turns)
      - ctx['run']['agent_results']: last outputs per agent (optional convenience)
      - ctx['state']: round counters + answer history
    """
    problem = ctx["input"]["problem"]
    specs = ctx.get("plan", {}).get("agent_specs", [])
    if not specs:
        raise RuntimeError("No agent_specs found. Planner/manual specs must run first.")

    llm = load_llm_from_env()
    runner = RuntimeAgent(llm=llm, max_retries=2)

    ctx["conversation"] = []
    ctx.setdefault("run", {})
    ctx["run"]["agent_results"] = []
    ctx["state"] = {
        "round": 0,
        "answer_history": [],
        "stable_streak": 0,
    }

    # helper to get schema by role (reuse your existing role-based fallback)
    def run_one(spec: Dict[str, Any], agent_input: str) -> Dict[str, Any]:
        return runner.run(spec=spec, problem=agent_input)

    last_answer: str | None = None

    for r in range(1, max_rounds + 1):
        ctx["state"]["round"] = r
        round_messages: list[Dict[str, Any]] = []

        # Round-robin: every agent speaks once per round
        for spec in specs:
            role = (spec.get("role") or "").lower()
            agent_input = build_agent_input(problem, ctx["conversation"], role)

            out = run_one(spec, agent_input)
            msg = {
                "round": r,
                "agent_id": spec.get("agent_id"),
                "role": role,
                "output": out,
            }
            ctx["conversation"].append(msg)
            round_messages.append(msg)

        # After the round, extract candidate answer and apply exit condition
        candidate = extract_candidate_answer(round_messages)

        if candidate is None:
            # no answer extracted; reset stability streak
            ctx["state"]["answer_history"].append(None)
            ctx["state"]["stable_streak"] = 0
            last_answer = None
            continue

        ctx["state"]["answer_history"].append(candidate)

        if last_answer is not None and candidate == last_answer:
            ctx["state"]["stable_streak"] += 1
        else:
            ctx["state"]["stable_streak"] = 0

        last_answer = candidate

        # stable_rounds=2 means we need 1 streak (two consecutive equal answers)
        if ctx["state"]["stable_streak"] >= (stable_rounds - 1):
            break

    # Optionally store last output per agent for downstream aggregate
    last_by_agent: Dict[str, Dict[str, Any]] = {}
    for m in ctx["conversation"]:
        last_by_agent[m["agent_id"]] = m

    ctx["run"]["agent_results"] = [
        {"agent_id": v["agent_id"], "role": v["role"], "output": v["output"]}
        for v in last_by_agent.values()
    ]


def role_kind(role: str) -> str:
    r = (role or "").strip().lower()

    tutor_like = {
        "tutor", "teacher", "solver", "explainer", "writer", "coach", "instructor"
    }
    checker_like = {
        "checker", "verifier", "critic", "reviewer", "auditor", "validator"
    }
    planner_like = {"planner", "orchestrator", "router"}

    if r in tutor_like:
        return "tutor_like"
    if r in checker_like:
        return "checker_like"
    if r in planner_like:
        return "planner"
    return "generic"

def generic_schema() -> Dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "message": {"type": "string"},
            "proposed_answer": {"type": "string"},
            "skills_used": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["message", "proposed_answer", "skills_used"],
    }


def main() -> int:
    load_dotenv()

    ctx = build_ctx_from_cli()
    node_route(ctx)

    if ctx["route"]["needs_planner"]:
        node_plan_specs(ctx)
    else:
        node_manual_specs(ctx)

    node_conversation_loop(ctx, max_rounds=10, stable_rounds=2)
    node_aggregate(ctx)
    print("State:", ctx["state"])


    print(ctx["final"])
    return 0


    node_manual_specs(ctx)
    node_run_agents(ctx)
    node_aggregate(ctx)

    print(ctx["final"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
