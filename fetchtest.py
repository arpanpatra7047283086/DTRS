import requests

url = "https://script.google.com/macros/s/AKfycbxt9p8ze5PtvuVHXOL51v-tPfvReLBg3MuWeGDl8-48QqEWQhwn4f_sY682G5Mo67na/exec"

payload = {
    "query": "ai is what",
    "response": "What is AI?",
    "intent": "Grammar Correction",
    "domain": "Language Processing"
}

r = requests.post(url, json=payload)

print(r.text)