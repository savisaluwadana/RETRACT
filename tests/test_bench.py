from retract.bench import measure

def test_sparse_and_dense():
    sparse = measure(1000,42)
    dense = measure(1000,42,True)
    assert sparse["correct"] and dense["correct"]
    assert sparse["affected"] == 50
    assert dense["affected"] == 1000
    assert sparse["reduction"] == 0.95
    assert dense["reduction"] == 0
