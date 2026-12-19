# pragma version ~=0.4.0

@deploy
def __init__():
    pass


@external
def lfg(t: bool):
    assert True == t  # dev: this is a dev message
