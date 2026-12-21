"""Legacy utilities - a file the new hire did not touch in this PR.

There is an N+1 here too, but it is not in the diff, so the intersection filter must remove it (verifies ③).
"""


def load_all(ids):
    out = []
    for i in ids:
        out.append(db.query(f"select * from t where id={i}"))
    return out
