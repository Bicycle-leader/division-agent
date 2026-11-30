from landqa_http import JsonHandler, hosted_library


class handler(JsonHandler):
    def do_GET(self):
        state = hosted_library().status()
        state["mode"] = "hosted"
        for doc in state["documents"]:
            doc["available"] = False
        self.send_json(state)

    do_HEAD = do_GET
