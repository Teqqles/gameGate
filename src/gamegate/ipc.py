import json


def encode(msg):
    return (json.dumps(msg) + "\n").encode("utf-8")


def decode(line):
    return json.loads(line.decode("utf-8"))
