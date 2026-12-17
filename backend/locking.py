"""Serialize state changes on a parent row across requests and workers."""

def lock_row(db, model, key, value):
    query = db.query(model).filter(key == value)
    if db.get_bind().dialect.name == "sqlite":
        query.update({key: key}, synchronize_session=False)
    return query.populate_existing().with_for_update().first()
