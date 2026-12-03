from classify import is_scammy, keep


def test_flags_upfront_and_no_interview():
    assert is_scammy("Data entry", "Upfront payment is required for software")
    assert is_scammy("Assistant", "You will pay for your own training before starting")
    assert is_scammy("Remote clerk", "No interview required, start today")


def test_legit_gigs_kept():
    assert keep("Python developer", ["python"], "Advance payment milestones; we pay on delivery. Interview with our CTO.", "Remote", "RemoteOK")
    assert not is_scammy("Technical writer", "Training provided; payment on each article")


def test_flags_chat_app_hiring_and_credential_grabs():
    assert is_scammy("Assistant", "Interview only on Telegram, start today")
    assert is_scammy("Data clerk", "Send us a copy of your passport before starting")
    assert is_scammy("Crypto helper", "Share your seed phrase to verify")


def test_legit_mentions_kept():
    assert not is_scammy("Telegram bot developer", "Build a bot on the Telegram API; apply via our site")
    assert not is_scammy("Wallet dev", "Implement private key storage in a secure enclave")
