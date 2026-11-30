from landqa_http import JsonHandler, hosted_library


class handler(JsonHandler):
    def do_POST(self):
        self.send_answer(hosted_library(), ())
