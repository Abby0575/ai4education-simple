import argparse

from openai import OpenAI
from agent import run_agents

#==============================================
# ReAct loop:
# 1. perceive the task
# 2. plan the agent team
# 3. run the agents
# 4. output the result
#==============================================

#==============================================
# perceive the task
#==============================================

def perceive_task(task: str) -> str:
        return task

"""
why use command line as input?

1. use input()
def perceive_task():
        task = input("Enter the task: ")
        return task

Everytime we run the program, we need to input the task

2. use file as input
def perceive_task():
        with open("task.txt", "r") as file:
                task =
        return task

If we want to change the task, we need to change the file

3. use command line as input
def perceive_task():
        task = sys.argv[1]
        return task

It's more convenient to use command line as input
"""

def parse_args():
        parser = argparse.ArgumentParser(

        )

        parser.add_argument("task")

        parser.add_argument("--mode",default="user", choices=["auto", "user","default"],help="auto: automatically decide the agent team, user: manually specify the agent team, default: use the default agent team")
        parser.add_argument("--number",default=1,type=int,help="Number of agents")
        parser.add_argument("--roles",default=None,help='Comma-separated roles, e.g. "tutor,checker,grader"')
        parser.add_argument("--prompts",default=None,help="Prompt key or prompt file path")
        parser.add_argument("--model",default="openai",choices=["openai", "gemini", "claude"], help="model to use must be one of openai, gemini, or claude")

        args = parser.parse_args()
        print(args)

        return args 


def verify_args(args):
        if args.mode == "auto":
                if args.number != 1 or args.roles is not None or args.prompts is not None:
                        raise ValueError("auto mode does not support number, roles, and prompts")
        if args.mode == "user":
                if args.number != 1 or args.roles is None or args.prompts is None:
                        raise ValueError("user mode requires number, roles, and prompts")
                
def build_request(args)-> dict:

        request = {
                "task": args.task,
                "mode": args.mode,
                "model": args.model,
                "agents": {
                        "number": args.number,
                        "roles": args.roles,
                        "prompts": args.prompts,
                }
        }
        return request
        

#============================================== 
# plan the agent team
#============================================== 

def decide_agent_spec(request: dict) -> dict:
        mode = request["mode"]

        if mode == "auto":
                return planner_agent_spec(request)
        
        if mode == "user":
                return user_agent_spec(request)


def user_agent_spec(request: dict) -> dict:
        """
        the style of all the agent spec:
        {
                "n": 1,
                "roles": ["tutor"],
                "prompts": {
                        "tutor": "..."
                },
                "policy": "sequential",
                "source": "user"
        }
        """
        user_agent_spec = call_user(request)

        return user_agent_spec

def call_user():
        user_json = llm_call_user()
        user_result = validate_user_json()

        return user_json

def validate_user_json():
        agents = user_json.get("agents", {})
        # what do the agents get? number, roles, and prompts
        # We should verify the type of number/roles/prompts， if they are None/0 and if number we type in equals len(roles) and len(list(prompts))
        # I would use ValueError to remind user to retype in the parameters

        user_n = agents.get("number")
        user_roles = agents.get("roles")
        user_prompts = agents.get("prompts")

        roles = user_roles   

         # 1) number: must be int and >= 1
        if user_n is None:
                raise ValueError("You must provide --number in user mode")
        if not isinstance(user_n, int):
                raise ValueError("--number must be an int")
        if user_n <= 0:
                raise ValueError("--number must be >= 1")

        # 2) roles: must be list[str] and non-empty
        if user_roles is None:
                raise ValueError("You must provide --roles in user mode")
        if not isinstance(user_roles, list):
                raise ValueError("--roles must be a list of role strings")
        if len(user_roles) == 0:
                raise ValueError("--roles cannot be empty")
        
        # clean roles
        roles = []
        for r in user_roles:
                if not isinstance(r, str):
                        raise ValueError("Each role must be a string")
        r = r.strip()
        if not r:
            raise ValueError("Role names cannot be empty")
        roles.append(r)
        
        # 3) number must match roles length
        if user_n != len(roles):
                raise ValueError("--number must equal len(--roles)")
        
        # 4) prompts: must be dict[str, str] and cover all roles
        if user_prompts is None:
                raise ValueError("You must provide --prompts in user mode")
        if not isinstance(user_prompts, dict):
                raise ValueError("--prompts must be a dict like {role: prompt}")

        for role in roles:
                if role not in user_prompts:
                        raise ValueError(f"Missing prompt for role: {role}")
                if not isinstance(user_prompts[role], str) or not user_prompts[role].strip():
                        raise ValueError(f"Prompt for role '{role}' must be a non-empty string")


        user_result = {
                "n": len(roles),
                "roles": roles,
                "prompts": user_prompts,
                "policy": "sequential",
                "source": "user",
                }

        return user_result

def planner_agent_spec(request: dict) -> dict:
        """
        the style of all the agent spec:
        {
                "n": 1,
                "roles": ["tutor"],
                "prompts": {
                        "tutor": "..."
                },
                "policy": "sequential",
                "source": "planner"
        }
        """
        planner_agent_spec = call_planner(request)

        return planner_agent_spec


def call_planner(request: dict) -> dict:
        planner_json = llm_call(request)
        planner_result = validate_planner_json(planner_json)

        return planner_result


def fallback_agent_spec() -> dict:
        return {
                "n": 1,
                "roles": ["solver"],
                "prompts": None,
                "policy":  "sequential",
                "source": "fallback",
        } 


def validate_planner_json(planner_json: dict) -> dict:
        """
        example:
                {
                "n": 3,
                "roles": ["planner", "solver", "checker"],
                "prompts": {
                        "planner": "...",
                        "solver": "...",
                        "checker": "..."
                }
                "policy": "sequential",
                "source": "agent",
        """
        if not isinstance(planner_json,dict):
                return fallback_agent_spec
        
        planner_n = planner_json.get("number")
        planner_roles = planner_json.get("roles") 
        planner_prompts = planner_json.get("prompts")
        # policy = planner_json.get("policy")
        # source = planner_json.get("source")
        if planner_n is None:
                return fallback_agent_spec()
        
        if not isinstance(planner_roles, list) or len(planner_roles) == 0:
                return fallback_agent_spec()
        
        cleaned_roles = []
        for role in planner_roles:
                if not isinstance(role, str):
                        return fallback_agent_spec()
                role = role.strip()
                if not role:
                        return fallback_agent_spec()
                cleaned_roles.append(role)

        
        return {
                "n": ,
                "roles": cleaned_roles,
                "prompts": planner_prompts,
                "policy": "sequential",
                "source" : "agent",
        }


def llm_call(request: dict) -> dict:
        task = (request.get("task") or "").strip()
        if not task:
                raise ValueError("request['task'] is required")
        
        system_prompt = (
                "You are an Agent-Planning module for an AI4Education system.\n"
                "Decide an agent team for the given user task.\n"
                "Return ONLY a JSON object that matches the provided JSON schema.\n"
                "No markdown. No explanations. No extra keys.\n"
                "Choose concise role names such as planner/solver/checker/explainer/grader/critic.\n"
        )

        user_prompt = f"User task:\n{task}\n"

        PLANNER_JSON_SCHEMA = {
        "name": "planner_output",
        "strict": True,
        "schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                        "roles": {
                                "type": "array",
                                "items": {"type": "string"},
                                "minItems": 1,
                        },
                        "policy": {
                                "type": "string",
                                "enum": ["sequential", "parallel", "debate", "self_refine"],
                        },
                        "prompts": {
                                "anyOf": [
                                        {"type": "null"},
                                        {"type": "object", "additionalProperties": {"type": "string"}},
                                ]
                        },
                },
                "required": ["roles"],
        },

        }

        client = OpenAI()

        model = request.get("model")
        if model == "openai":
                model = "gpt-4o-mini"
        elif model == "gemini":
                model = "gemini-1.5-flash"
        elif model == "claude":
                model = "claude-3-5-sonnet-20240620"
        
        response = client.responses.create(
                input=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                ],
                text={
                        "format": {
                                "type": "json_schema",
                                "json_schema": PLANNER_JSON_SCHEMA,
                        }
                },
                model=model,
        )
        planner_json = response.output_text
        return planner_json

def output_result(result):
        result = run_agents(
                task = request["task"],
                agent_spec = agent_spec
        )
        print(result)
        
def main():
    args = parse_args()
    request = build_request(args)
    agent_spec = resolve_agent_spec(request)
    result = run_agents(request["task"], agent_spec)
    output_result(result)

if __name__ == "__main__":
    main()