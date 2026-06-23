from flask import Flask, jsonify
import ollama
import random
import requests
import os
from dotenv import load_dotenv
import threading
import time
import sys

load_dotenv()

app = Flask(__name__)

# -----------------------------
# Configuration
# -----------------------------

SPREADSHEET_NAME = os.getenv("SPREADSHEET_NAME", "GrammarDataset")
CREDENTIALS_FILE = os.getenv("CREDENTIALS_FILE", "credentials.json")
CACHE_FILE = os.getenv("CACHE_FILE", "generated_cache.txt")
APPS_SCRIPT_URL = os.getenv("APPS_SCRIPT_URL")

BATCH_INTERVAL_SECONDS = 10 # Time in seconds to wait before sending a partial batch
DOMAIN = "Language Processing"
INTENT = "Grammar Correction"
AUTHOR = "arpan"

TOPICS = [
    "artificial intelligence",
    "asking for help",
    "buying food",
    "greeting someone",
    "using technology",
    "going to the doctor",
    "school projects",
    "education",
    "travel",
    "sports",
    "music",
    "weather",
    "shopping",
    "coding",
]

# -----------------------------
# Google Apps Script URL Check
# -----------------------------
if not APPS_SCRIPT_URL:
    print("Error: APPS_SCRIPT_URL is not set in the environment.", file=sys.stderr)
    sys.exit(1)

# -----------------------------
# Duplicate Cache
# -----------------------------

existing = set()
cache_lock = threading.Lock() # Lock for thread-safe access to the cache

if os.path.exists(CACHE_FILE):
    with open(CACHE_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip().lower()
            if line:
                existing.add(line)

print("Loaded cache:", len(existing))


def save_cache(text):
    with cache_lock:
        with open(CACHE_FILE, "a", encoding="utf-8") as f:
            f.write(text.lower() + "\n")


# List of known bad/generic responses to filter out
BAD_RESPONSES = {
    "the corrected sentences are:",
    "the corrected sentence is:",
    "you're welcome! here's the corrected version:",
    "here is the corrected sentence:",
    "here are the corrected sentences:",
    "sure, here is the corrected version:",
    "of course, here's the correction:",
    "i have corrected the grammar for you:",
}

# Phrases indicating the model refused the prompt
REFUSAL_PHRASES = {
    "i'm sorry",
    "i cannot",
    "i can't",
    "i am not able",
    "i am unable",
    "as an ai",
}

def generate_pair():

    topic = random.choice(TOPICS)

    bad_prompt = f"""Task: Create one short, simple sentence about "{topic}" with noticeable grammatical errors. The sentence must be in broken English.

Examples:
ai is what
phone use how
weather good today no
me buy food where

Output only one sentence.
Broken English Sentence:"""

    bad = ollama.generate(
        model="qwen2.5:0.5b",
        prompt=bad_prompt,
        options={
            "temperature": 0.8,
            "stop": ["\n"]
        }
    )

    query = bad["response"].strip().replace('"', "")

    good_prompt = f"""Correct the grammar of the broken sentence. Provide only the corrected sentence as the output.

Broken: ai is what
Correct: What is AI?

Broken: yesterday i go market
Correct: Yesterday, I went to the market.

Broken: {query}
Correct:"""

    good = ollama.generate(
        model="qwen2.5:0.5b",
        prompt=good_prompt,
        options={
            "temperature": 0.1,
            "stop": ["\n"]
        }
    )

    response = (
        good["response"]
        .replace("Correct:", "")
        .replace('"', "")
        .strip()
    )

    return query, response

def get_validated_pair():
    """Generates pairs until it gets a valid one."""
    while True:
        query, response = generate_pair()
        
        # 0. Check if the initial query is a model refusal
        query_lower = query.lower()
        if any(phrase in query_lower for phrase in REFUSAL_PHRASES):
            continue

        # 1. Check if the response is empty or a known bad phrase
        if not response or response.lower().strip() in BAD_RESPONSES:
            continue

        # 2. Check if the query and response are identical (no correction was made)
        if query.lower().strip() == response.lower().strip():
            continue

        return query, response

@app.route("/")
def home():

    return jsonify({
        "status": "running"
    })


@app.route("/generate")
def generate():

    while True:

        query, response = get_validated_pair()

        key = query.lower().strip()

        with cache_lock:
            if key in existing:
                continue
            existing.add(key)
        
        save_cache(key) # save_cache is already thread-safe

        payload = {
            "query": query,
            "response": response,
            "intent": INTENT,
            "domain": DOMAIN,
            "author": AUTHOR
        }

        # Send data to Google Apps Script
        requests.post(APPS_SCRIPT_URL, json=payload)

        return jsonify({
            "saved": True,
            "query": query,
            "response": response,
        })


BATCH_SIZE = 100 # Define a batch size for sending data to Google Apps Script

@app.route("/generate/<int:n>")
def generate_many(n):

    count = 0
    batch_payloads = []
    successful_sends = 0

    while count < n:

        query, response = get_validated_pair()

        key = query.lower().strip()
        with cache_lock:
            if key in existing:
                continue
            existing.add(key)
        
        save_cache(key) # save_cache is already thread-safe

        batch_payloads.append({
            "query": query,
            "response": response,
            "intent": INTENT,
            "domain": DOMAIN,
            "author": AUTHOR
        })

        count += 1

        if len(batch_payloads) >= BATCH_SIZE or count == n:
            try:
                # Send batched data to Google Apps Script
                # The Apps Script will need to be updated to handle a list of payloads.
                # Example: e.postData.contents will be a JSON string like '{"data": [...]}'
                # In Apps Script, you'd parse it: var data = JSON.parse(e.postData.contents).data;
                # Then iterate through 'data' to append rows.
                response_from_script = requests.post(APPS_SCRIPT_URL, json={"data": batch_payloads}, timeout=10) # Added timeout
                response_from_script.raise_for_status() # Raise an exception for HTTP errors
                print(f"Successfully sent a batch of {len(batch_payloads)} items. Total sent: {successful_sends + len(batch_payloads)}")
                successful_sends += len(batch_payloads)
                batch_payloads = [] # Clear the batch after successful send
            except requests.exceptions.RequestException as e:
                print(f"Error sending batch to Google Apps Script: {e}", file=sys.stderr)
                # Depending on requirements, you might want to retry or log these failed batches.
                # For now, we'll just log and clear the batch to avoid infinite loops on a bad batch.
                batch_payloads = [] # Clear the batch to avoid resending the same problematic batch

    return jsonify({
        "generated_attempts": n,
        "successfully_sent_to_apps_script": successful_sends
    })


def background_data_generator():
    """
    A function to run in a background thread that continuously generates
    and sends data.
    """
    print("🚀 Starting background data generator...")

    while True:
        query, response = get_validated_pair()

        key = query.lower().strip()
        # Check for duplicates in a thread-safe way
        with cache_lock:
            if key in existing:
                print(f"Duplicate found, skipping: {key}")
                continue
            existing.add(key)
        
        save_cache(key)

        # This payload format matches what your fetchtest.py and Apps Script expect
        payload = {
            "query": query,
            "response": response,
            "intent": INTENT,
            "domain": DOMAIN,
            "author": AUTHOR
        }
        
        try:
            print(f"Sending single item: {payload['query']}")
            # Send the single data object
            requests.post(APPS_SCRIPT_URL, json=payload, timeout=15)
        except requests.exceptions.RequestException as e:
            print(f"Error sending single item to Google Apps Script: {e}", file=sys.stderr)
        
        # Wait for 10 seconds before generating and sending the next item
        print("--- Waiting for 10 seconds ---")
        time.sleep(10)


if __name__ == "__main__":
    # Start the background thread for automatic data generation
    # The `daemon=True` flag ensures the thread will exit when the main app exits.
    bg_thread = threading.Thread(target=background_data_generator, daemon=True)
    bg_thread.start()

    app.run(
        host="0.0.0.0",
        port=5000,
        debug=True
    )