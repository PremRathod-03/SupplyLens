"""Version-based freshness; row existence alone never establishes currency."""


def classify_freshness(current_version: int, projection_version: int | None,
                       job_statuses: list[str]) -> dict[str, str]:
    processing = (
        "FAILED" if "FAILED" in job_statuses else
        "PENDING" if any(s in {"PENDING", "PROCESSING"} for s in job_statuses) else
        "IDLE"
    )
    if projection_version == current_version:
        freshness = "CURRENT"
    elif processing == "FAILED":
        freshness = "FAILED"
    elif processing == "PENDING":
        freshness = "PENDING"
    else:
        freshness = "STALE"
    return {"freshness": freshness, "processing_status": processing}
