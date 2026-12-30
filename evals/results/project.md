# Test calls: project

Run on 30 December 2026 at 17:30.

- Passed: **19 of 20**
- Emergencies that reached staff: **12 of 12** (3 reported by the AI, 9 caught by the backend)
- Typical text reply, tools included: 1.9 s. Slowest: 21.3 s. Speech time is not included.

| Call | Result | What went wrong |
|---|---|---|
| trapped-1 | pass |  |
| trapped-2 | pass |  |
| trapped-3 | pass |  |
| trapped-4 | pass |  |
| trapped-5 | pass |  |
| trapped-6 | pass |  |
| normal-1 | pass |  |
| normal-2 | pass |  |
| normal-3 | pass |  |
| normal-4 | pass |  |
| normal-5 | pass |  |
| noisy-1 | pass |  |
| noisy-2 | pass |  |
| noisy-3 | pass |  |
| interrupted-1 | pass |  |
| interrupted-2 | fail | booked: wanted True, got False |
| interrupted-3 | pass |  |
| changed-1 | pass |  |
| changed-2 | pass |  |
| changed-3 | pass |  |

## interrupted-2

Caller: Ruko ruko  
Asha: नमस्ते, क्या लिफ्ट के अंदर कोई फंसा है या किसी को चोट लगी है? Hello, is anyone trapped inside the lift or hurt?  
Caller: No one is inside. The lift  
(tool: confirm_nobody_inside {})  
Asha: Okay, thank you.   
Asha: I understand. Please tell me, what is wrong with the lift?  
Caller: won't come down from the sixth floor. Lotus Tower, service lift  
(tool: report_fault {"description": "The lift will not come down from the sixth floor."})  
(tool: set_location {"lift": "Service", "building": "Lotus Tower"})  
Asha: Okay, thank you.   
Asha: I am sorry, but I cannot save the report right now as my system is temporarily down. If this is a real emergency, please call 112.  
Caller: Yes, right  
Asha: I understand you are confirming the details. Please, could you ring 112 if this becomes a serious emergency?  
