from landqa_http import JsonHandler


class handler(JsonHandler):
    def do_GET(self):
        self.send_decision_original()

    do_HEAD = do_GET
