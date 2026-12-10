"""Run the forward-performance updater once from the project root."""
import json
import logging

from agent.performance import update_pending_outcomes, get_performance_report

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(json.dumps({
        "update": update_pending_outcomes(),
        "report": get_performance_report(),
    }, default=str, indent=2))
