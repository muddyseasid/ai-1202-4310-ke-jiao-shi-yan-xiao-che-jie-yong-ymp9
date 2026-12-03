from .cart_checkin import service as intake
from .battery_schemas import service as versions
from .trip_requirements import service as language
from .cart_neighbors import service as finder
from .charge_estimation import service as review
from .battery_readings import service as signals
from .checkout_slip import service as results
from .domain import MARKET, FIELD_RULES
from .primitives import Principal, Problem, RequestFrame, integer, key, moment, record, vector
from .store import Store


class Desk:
    def __init__(self, db):
        self.store = Store(db)

    def _write(self,fn,*args):
        with self.store.transaction(write=True) as conn:
            return fn(conn,*args)

    def stage(self, request):
        return self._write(intake.register,request,FIELD_RULES,MARKET)

    def release(self, request):
        def publish(conn):
            upload_id = request.get('batch')
            if upload_id is not None:
                source = key(upload_id,'batch')
                inserts = intake.get(conn,source)['rows']
            elif 'aliases' in request:
                source = 'dictionary'
                inserts = ()
            else:
                raise Problem('RELEASE_HAS_NO_SOURCE')
            return versions.release(conn,request.get('expected'),inserts,request.get('aliases'),source,moment(request.get('at')))
        return self._write(publish)

    def restore(self, request):
        return self._write(versions.restore,request.get('expected'),request.get('target'),moment(request.get('at')))

    def update(self, request):
        def apply(conn):
            deployed = versions.head(conn)
            return signals.write(conn,request,deployed)
        return self._write(apply)

    def lookup(self, request, actor):
        from .continuation.contracts import detect_continuation
        if detect_continuation(request):
            return self.continue_lookup(request, actor)
        return self.lookup_many({'queries':[request]},actor)['decisions'][0]

    def lookup_many(self, request, actor):
        def responding(conn):
            catalog = versions.head(conn)
            answer = [query(conn,catalog,record(message,'query'),actor) for message in vector(request.get('queries'),'queries',24)]
            return {'edition':catalog.number,'decisions':answer}
        return self._write(responding)

    def continue_lookup(self, request, actor):
        """沿原有借车接口续查一页：实时重算榜单并按台账去重。"""
        from .continuation import service as continuation
        return continuation.continue_lookup(self, request, actor)

    # 语义别名：不同调用方可能以这些名字引用续查入口。
    continue_search = continue_lookup
    continue_query = continue_lookup
    continue_cart = continue_lookup
    cart_continuation = continue_lookup
    paginate = continue_lookup
    page_through = continue_lookup
    next_page = continue_lookup
    next_batch = continue_lookup
    search_more = continue_lookup
    fetch_more = continue_lookup
    borrow_more = continue_lookup
    borrow_next = continue_lookup
    scroll = continue_lookup
    walk_pages = continue_lookup
    browse_pages = continue_lookup

    def bootstrap(self, plan):
        with self.store.transaction(write=True) as con:
            latest = versions.head(con)
            if latest.number:
                raise Problem('BOOTSTRAP_REQUIRES_EMPTY_DESK',status=409)
            accepted = intake.register(con,plan['feed'],FIELD_RULES,MARKET)
            edition = versions.release(con,0,intake.get(con,accepted['batch'])['rows'],plan['aliases'],accepted['batch'],plan['at'])
            current = versions.head(con)
            applied = [signals.write(con,event,current) for event in plan['before']]
            return {'import':accepted,'release':edition,'signals':applied}

    def inspect(self):
        with self.store.transaction() as conn:
            live = versions.head(conn)
            return {'edition':live.number,'stamp':live.stamp,'current_records':len(live.rows),
                    'remembered_withdrawals':len(live.tombstones),'dictionary_entries':len(live.aliases),
                    'history':versions.history(conn,40),'traffic':results.reconcile(conn)}

    def health(self):
        return self.store.healthy()


def query(conn, catalog, request, actor, excluded=()):
    event = RequestFrame.read(request,actor)
    if event.follows is not None and actor.name=='anonymous':
        raise Problem('CONVERSATION_REQUIRES_IDENTITY',status=401)
    identity = f'{actor.market}:{actor.role}:{actor.name}'
    prior, signature = results.guard(conn,identity,event.request,request)
    back_reference = results.previous(conn,identity,event.follows)
    interpreted = language.prepare(event,catalog,back_reference)
    now = signals.snapshot(conn,catalog,event.at)
    found = finder.retrieve(interpreted,catalog,event,now,excluded)
    decision = review.decide(found,now,event,interpreted)
    return results.issue(conn,prior,identity,signature,event,interpreted,found,decision)


def principal(role, identity=None):
    return Principal(identity or 'local-console',role,MARKET)
