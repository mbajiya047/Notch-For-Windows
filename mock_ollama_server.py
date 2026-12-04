import http.server
import socketserver
import json
import time

PORT = 11434

MODELS = [
    {"name": "llama3:latest", "model": "llama3:latest", "details": {"family": "llama"}},
    {"name": "qwen2.5:latest", "model": "qwen2.5:latest", "details": {"family": "qwen"}},
    {"name": "mistral:latest", "model": "mistral:latest", "details": {"family": "mistral"}},
    {"name": "gemma2:latest", "model": "gemma2:latest", "details": {"family": "gemma"}}
]

class MockOllamaHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/tags" or self.path == "/api/tags/":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            data = {"models": MODELS}
            self.wfile.write(json.dumps(data).encode("utf-8"))
        elif self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"Ollama is running (Mock Test Server)")
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path == "/api/chat" or self.path == "/api/chat/":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode("utf-8")
            try:
                req_data = json.loads(body)
                messages = req_data.get("messages", [])
                last_user_msg = messages[-1]["content"] if messages else "Hello"
                model = req_data.get("model", "llama3")
            except Exception:
                last_user_msg = "Hello"
                model = "llama3"

            # Formulate smart test response
            user_lower = last_user_msg.lower()
            if "summarize" in user_lower:
                reply = (
                    "**Summary of Clipboard / Text:**\n"
                    "• Core subject identified and condensed into key findings.\n"
                    "• The provided snippet demonstrates functional Windows desktop utility design.\n"
                    "• Ready for immediate local execution."
                )
            elif "translate" in user_lower:
                reply = "Here is the English translation:\n\"" + last_user_msg.split("\n")[-1].strip('"') + "\""
            elif "explain" in user_lower:
                reply = (
                    "**Analysis & Explanation:**\n"
                    "This input covers local AI integration, Windows quick controls, and clipboard event hooks. "
                    "Everything runs entirely on your local machine with zero data leaving your PC."
                )
            elif "who are you" in user_lower or "what are you" in user_lower:
                reply = f"I am your Windows Notch AI Assistant running locally with {model} on your Windows laptop!"
            else:
                reply = (
                    f"Hello from local model **{model}**! 👋\n\n"
                    f"I received your request: *\"{last_user_msg[:60]}\"*\n\n"
                    "Your Windows Notch AI is connected to localhost:11434 with token streaming, system audio controls, and clipboard monitoring active!"
                )

            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()

            # Stream response word-by-word
            words = reply.split(" ")
            for i, word in enumerate(words):
                chunk = {
                    "model": model,
                    "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "message": {
                        "role": "assistant",
                        "content": word + (" " if i < len(words) - 1 else "")
                    },
                    "done": False
                }
                self.wfile.write((json.dumps(chunk) + "\n").encode("utf-8"))
                self.wfile.flush()
                time.sleep(0.04) # 40ms stream delay for realistic typing effect

            # Send done
            done_chunk = {
                "model": model,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "message": {"role": "assistant", "content": ""},
                "done": True
            }
            self.wfile.write((json.dumps(done_chunk) + "\n").encode("utf-8"))
            self.wfile.flush()

        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass # suppress console logging clutter

def start_server():
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", PORT), MockOllamaHandler) as httpd:
        print(f"Mock Ollama Localhost Server running on http://127.0.0.1:{PORT}")
        httpd.serve_forever()

if __name__ == "__main__":
    start_server()
