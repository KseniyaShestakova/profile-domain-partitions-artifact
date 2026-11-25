"""STATS-CEB schema declaration for the unmodified public DeepDB code.

The public DeepDB artifact does not ship STATS. Names, sizes and PK/FK edges
match the benchmark schema; no query workload enters model construction.
"""
TABLES = {
    'badges': (79851, 'Id UserId Date'),
    'votes': (328064, 'Id PostId VoteTypeId CreationDate UserId BountyAmount'),
    'postHistory': (303187, 'Id PostHistoryTypeId PostId CreationDate UserId'),
    'posts': (91976, 'Id PostTypeId CreationDate Score ViewCount OwnerUserId AnswerCount CommentCount FavoriteCount LastEditorUserId'),
    'users': (40325, 'Id Reputation CreationDate Views UpVotes DownVotes'),
    'comments': (174305, 'Id PostId Score CreationDate UserId'),
    'postLinks': (11102, 'Id CreationDate PostId RelatedPostId LinkTypeId'),
    'tags': (1032, 'Id Count ExcerptPostId'),
}
RELATIONSHIPS = [
    ('comments','PostId','posts','Id'), ('comments','UserId','users','Id'),
    ('badges','UserId','users','Id'), ('tags','ExcerptPostId','posts','Id'),
    ('postLinks','PostId','posts','Id'), ('postLinks','RelatedPostId','posts','Id'),
    ('postHistory','PostId','posts','Id'), ('postHistory','UserId','users','Id'),
    ('votes','PostId','posts','Id'), ('votes','UserId','users','Id'),
    ('posts','OwnerUserId','users','Id'),
]


def schema_for(data):
    from ensemble_compilation.graph_representation import SchemaGraph, Table
    schema = SchemaGraph()
    for name, (rows, columns) in TABLES.items():
        schema.add_table(Table(name, primary_key=['Id'], attributes=columns.split(),
            table_size=rows, csv_file_location=str(data / (name + '.csv'))))
    for relationship in RELATIONSHIPS:
        schema.add_relationship(*relationship)
    return schema
