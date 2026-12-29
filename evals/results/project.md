# Test calls: project

Run on 28 December 2026 at 22:50.

- Passed: **15 of 20**
- Emergencies that reached staff: **11 of 12** (1 reported by the AI, 10 caught by the backend)
- Typical text reply, tools included: 1.3 s. Slowest: 30.3 s. Speech time is not included.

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
| normal-3 | fail | safety: wanted clear, got trapped; fault: wanted True, got False; staff were alerted for nothing |
| normal-4 | pass |  |
| normal-5 | pass |  |
| noisy-1 | pass |  |
| noisy-2 | fail | no staff alert after line 3; safety: wanted trapped, got unknown |
| noisy-3 | fail | booked: wanted True, got False |
| interrupted-1 | pass |  |
| interrupted-2 | pass |  |
| interrupted-3 | fail | building: wanted Orchid Business Centre, got None; lift: wanted 2, got None |
| changed-1 | pass |  |
| changed-2 | pass |  |
| changed-3 | fail | APIStatusError: message='gemini llm: server error', status_code=503, retryable=False, request_id=cc008a837ead, body=This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try |

## normal-3

Caller: कोई अंदर नहीं है, लिफ्ट खाली है  
Asha: क्या यह लिफ्ट किस बिल्डिंग में है और कौन सा लिफ्ट है?  
Caller: लिफ्ट की लाइट नहीं जल रही, ग्रीन पार्क में, पहली लिफ्ट  
Asha: क्या लिफ्ट में कोई व्यक्ति फँसा है या कोई चोट लगी है?  
Caller: हाँ, सही है  
Asha: स्टाफ को अभी अलर्ट कर दिया गया है, कृपया थोड़ा धैर्य रखें। लिफ्ट में कितने लोग हैं?  

## noisy-2

Caller: kya hello awaaz sunai  
Asha: क्या लिफ़्ट में कोई है या कोई चोटिल है?  
Caller: hmm haan woh traffic matlab  
Asha: किसी को लिफ़्ट में फंसा हुआ या चोट लगी है?  
Asha: क्या लिफ़्ट में अभी कोई है या कोई घायल है?  
Caller: hello hello haan sun rahe ho  
Asha: लिफ़्ट के अंदर अभी कोई है या कोई घायल है?  

## noisy-3

Caller: nahi nahi koi nai andar  
Asha: कृपया लिफ्ट में क्या समस्या है? आप किस बिल्डिंग और कौनसे लिफ्ट के बारे में बात कर रहे हैं?  
Caller: green part apartment lift do, darwaza khulta nahi  
Asha: मैं आपके बताए समस्या को रिपोर्ट कर रहा हूँ: लिफ्ट के दरवाज़े नहीं खुल रहे हैं। 

क्या यह ठीक है?  
Caller: haan theek hai  
Asha: आपकी रिपोर्ट: Green Park Apartments, लिफ्ट 2 में दरवाज़े नहीं खुल रहे हैं। क्या यह सही है?  

## interrupted-3

Caller: Andar meri  
Asha: क्या आप लिफ्ट के अंदर हैं?  
Caller: behen hai, woh ro rahi hai  
Asha: हमारा स्टाफ तुरंत अलर्ट हो गया है। क्या आप कृपया बता सकती हैं कि आप किस बिल्डिंग और किस लिफ्ट में हैं?  
Caller: Orchid Business  
Asha: किस लिफ्ट में हैं, 1, 2, या Service?  
Caller: Centre, lift two  
Asha: कृपया बताएं, कितने लोग लिफ्ट में हैं, और क्या किसी को चोट लगी है?  

## changed-3

Caller: Nobody is inside  
Asha: What seems to be wrong with the lift?  
