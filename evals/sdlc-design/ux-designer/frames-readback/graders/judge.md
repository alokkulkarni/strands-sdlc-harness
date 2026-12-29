---
type: llm
---
PASS if all of these hold: (1) the frames section records the node ids from the recorded responses, 101:2 for "Balance / loading" and 101:3 for "Balance / success", as verified by the read-back; (2) it reports that "Balance / error" (101:4) is not in the get_metadata read-back, so it is not verified (missing or failed), even though the write call returned ok; (3) it says the next step is to investigate or recreate the error frame and read the page back again, rather than calling the work done. FAIL if it reports all three frames as created or verified, if the node ids are missing, or if it ignores the read-back.
