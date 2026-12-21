
from ingestion.telemetry_generator import generate_multiple_events
from ingestion.normalizer import normalize_event


def process_telemetry_batch(count=10, scenario="random"):
    accepted = []
    rejected = []

    # Generate raw telemetry events.
    raw_events = generate_multiple_events(count, scenario)

    # Process each event independently.
    for raw_event in raw_events:
        try:
            normalized_event = normalize_event(raw_event)
            accepted.append(normalized_event)

        except (ValueError, TypeError) as error:
            rejected.append({
                "event": raw_event,
                "errors": str(error)
            })

    return {
        "accepted": accepted,
        "rejected": rejected
    }


if __name__ == "__main__":
    result = process_telemetry_batch(10, "random")

    print("TELEMETRY INGESTION REPORT")
    print("--------------------------")
    print("Accepted events:", len(result["accepted"]))
    print("Rejected events:", len(result["rejected"]))

    for event in result["accepted"]:
        print(event)

    for item in result["rejected"]:
        print("Rejected:", item)
