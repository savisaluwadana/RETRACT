import pytest
from retract.policy import PaymentPolicy,PolicyViolation,transfer_fields,balances

def policy():
    return PaymentPolicy("USD",{"a":100,"b":0},50,("b",))

@pytest.mark.parametrize("amount",[0,-1,51,True,1.5])
def test_amount_bounds(amount):
    with pytest.raises(PolicyViolation):
        transfer_fields(policy(),{"simulated":True,"currency":"USD","source":"a","destination":"b","amount_minor":amount})

def test_conservation_and_bad_pair():
    pair=[{"id":"1","account":"a","delta":-40,"action_id":"x","kind":"TRANSFER"},{"id":"2","account":"b","delta":40,"action_id":"x","kind":"TRANSFER"}]
    assert balances(policy(),pair)=={"a":60,"b":40}
    with pytest.raises(PolicyViolation):
        balances(policy(),pair[:1])
    with pytest.raises(PolicyViolation):
        balances(policy(),pair+pair)
