from classify import is_scammy, keep


def test_flags_upfront_and_no_interview():
    assert is_scammy("Data entry", "Upfront payment is required for software")
    assert is_scammy("Assistant", "You will pay for your own training before starting")
    assert is_scammy("Remote clerk", "No interview required, start today")


def test_legit_gigs_kept():
    assert keep("Python developer", ["python"], "Advance payment milestones; we pay on delivery. Interview with our CTO.", "Remote", "RemoteOK")
    assert not is_scammy("Technical writer", "Training provided; payment on each article")
