from gamegate.ipc import encode, decode, req_quiz_pass, resp_status

def test_roundtrip_encode_decode():
    msg = req_quiz_pass("extend")
    line = encode(msg)
    assert line.endswith(b"\n")
    assert decode(line) == msg

def test_status_response_shape():
    r = resp_status(mode="play", remaining_seconds=1200, can_extend=True, band="child")
    assert r["type"] == "status"
    assert r["remaining_seconds"] == 1200
    assert r["can_extend"] is True
