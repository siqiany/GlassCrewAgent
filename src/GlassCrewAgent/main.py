import sys
import os
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from src.GlassCrewAgent.crew import kickoff_with_input

if __name__ == '__main__':
    if len(sys.argv) > 1:
        user_input = " ".join(sys.argv[1:]).strip()
    else:
        user_input = input("Enter your glass-material research request: ").strip()
    if not user_input:
        raise SystemExit("A non-empty research request is required.")
    result = kickoff_with_input(user_input)
    print(result)
