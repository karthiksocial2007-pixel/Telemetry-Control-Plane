
"""
Phase B banking telemetry ingestion pipeline.

Flow:
Banking Generator -> Normalizer -> Validator
                 -> Accepted / Rejected events
"""

from ingestion.banking_event_generator import generate_events
from ingestion.normalizer import normalize_event


def process_banking_telemetry_batch(
    count=10,
    scenario="random",
    tenant_id=None,
    service_name=None,
):
    """
    Generate, normalize and validate a batch of banking telemetry events.

    Returns:
        {
            "accepted": [...],
            "rejected": [...]
        }
    """

    accepted = []
    rejected = []

    # Generate raw banking telemetry.
    try:
        raw_events = generate_events(
            count=count,
            scenario=scenario,
            tenant_id=tenant_id,
            service_name=service_name,
        )
    except (ValueError, TypeError) as error:
        raise ValueError("Banking event generation failed: " + str(error))

    # Process every event independently.
    for raw_event in raw_events:
        try:
            normalized_event = normalize_event(raw_event)
            accepted.append(normalized_event)

        except (ValueError, TypeError) as error:
            rejected.append({
                "event": raw_event,
                "errors": str(error),
            })

    return {
        "accepted": accepted,
        "rejected": rejected,
    }


if __name__ == "__main__":

    result = process_banking_telemetry_batch(
        count=20,
        scenario="random",
    )

    print("\nBANKING TELEMETRY INGESTION REPORT")
    print("----------------------------------")
    print("Accepted events:", len(result["accepted"]))
    print("Rejected events:", len(result["rejected"]))

    for event in result["accepted"]:
        print(event)

    for item in result["rejected"]:
        print("\nRejected event:")
        print(item)
