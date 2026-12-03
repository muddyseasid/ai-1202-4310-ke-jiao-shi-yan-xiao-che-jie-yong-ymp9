"""续查分页（M8）回归：沿原有借车接口连续翻找替补实验小车。

覆盖需求中的四条硬约束：
1. 每次只交本页车位清单，跨页车位编号不重复、最终全覆盖；
2. 续查不锁初页快照：中途掉电不达标或被停用的旧排位立即失效重算；
3. 充满/解除检修/新发布的合规车在下一页及时可见，不被动态换榜跳过；
4. 同一需求重试续查时，前页已给出的车位编号不会重复露面。
"""

from copy import deepcopy

from cartcharge.desk import Desk, principal
from cartcharge.domain import ROUTE
from cartcharge.http_api import dispatch
from cartcharge.primitives import Problem
from tests import Workspace


FACTS = {'distance_km': 2.0, 'reserve_percent': 12.0, 'connector': 'mag',
         'max_age': 240, 'allow_floor': True}
ALIASES = [{'term': '小跑车', 'target': '科教 小车'}]


def spot(key, *, charge=90.0, capacity=100.0, wh_km=10.0, cycles=5,
         guaranteed=1.5, revision=1, epoch=1, audience=('reader', 'reviewer'),
         opens=None, closes=None, label=None):
    return {
        'key': key,
        'revision': revision,
        'label': label or f'科教磁轨车位{key}',
        'body': '科教小车采用磁吸触点，短课电量按当前标定表换算，可连续翻页替补。',
        'market': 'classroom',
        'group': 'hall',
        'opens': opens if opens is not None else 1796173200,
        'closes': closes if closes is not None else 1796263200,
        'audience': list(audience),
        'tags': ['科教', '小车'],
        'fields': {'battery_epoch': epoch, 'capacity_wh': capacity,
                   'connector': 'mag', 'cycles': cycles,
                   'guaranteed_km': guaranteed, 'nominal_percent': charge,
                   'wh_km': wh_km},
    }


class TestContinuation(Workspace):
    def install_spots(self, rows, batch='spot-shipment', aliases=None, at=None):
        staged = self.desk.stage({'batch': batch, 'rows': rows})
        released = self.desk.release({'batch': batch, 'expected': 0,
                                      'aliases': ALIASES if aliases is None else aliases,
                                      'at': at if at is not None else self.at})
        return staged, released

    def seek(self, request, *, limit=3, cursor=None, at=None, query='找 小跑车',
             continuation=True, **extra):
        message = {'at': self.at if at is None else at, 'request': request,
                   'query': query, 'facts': deepcopy(FACTS), 'limit': limit}
        if continuation:
            message['continuation'] = True
        if cursor is not None:
            message['cursor'] = cursor
        message.update(extra)
        return self.desk.lookup(message, self.reader)

    def keys(self, page):
        return [row['key'] for row in page['rows']]

    def drain(self, first, *, prefix='drain', at_base=None):
        pages = [first]
        cursor = first.get('cursor')
        number = 2
        while cursor:
            page = self.seek(f'{prefix}-{number}', limit=first['page_size'],
                             cursor=cursor,
                             at=None if at_base is None else at_base + number * 30)
            pages.append(page)
            cursor = page.get('cursor')
            number += 1
            if number > 200:
                raise AssertionError('continuation did not terminate')
        return pages

    def test_pages_partition_the_live_ranking_without_repeat(self):
        self.install_spots([spot(f'spot-{i:02d}') for i in range(1, 10)])
        first = self.seek('seq-1', limit=3)
        self.assertEqual(self.keys(first), [f'spot-{i:02d}' for i in range(1, 4)])
        self.assertEqual(first['page'], 1)
        self.assertEqual(first['page_size'], 3)
        self.assertTrue(first['has_more'])
        self.assertIsNotNone(first['cursor'])
        self.assertEqual(first['continuation']['session_id'], first['continuation']['session'])
        self.assertEqual(first['metrics']['considered'],
                         first['metrics']['eligible'] + first['metrics']['withheld'])
        self.assertEqual(first['versions'], {'terms': 1, 'index': 1, 'policy': 1, 'receipt': 1})

        second = self.seek('seq-2', limit=3, cursor=first['cursor'])
        self.assertEqual(self.keys(second), [f'spot-{i:02d}' for i in range(4, 7)])
        self.assertEqual(second['page'], 2)
        third = self.seek('seq-3', limit=3, cursor=second['cursor'])
        self.assertEqual(self.keys(third), [f'spot-{i:02d}' for i in range(7, 10)])
        self.assertFalse(third['has_more'])
        self.assertIsNone(third['cursor'])
        self.assertEqual(third['continuation']['exhausted'], True)

        delivered = [key for page in (first, second, third) for key in self.keys(page)]
        self.assertEqual(len(delivered), len(set(delivered)))
        self.assertEqual(set(delivered), {f'spot-{i:02d}' for i in range(1, 10)})
        # 每页只交本页清单，行内保留业务理由与对象修订号。
        self.assertTrue(all(row['reason'] == 'RANGE_ESTIMATED' for row in third['rows']))
        self.assertTrue(all(row['revision'] == 1 for row in third['rows']))

    def test_retrying_a_page_replays_it_and_keeps_prior_numbers_absent(self):
        self.install_spots([spot(f'spot-{i:02d}') for i in range(1, 7)])
        first = self.seek('retry-1', limit=2)
        second_message = {'at': self.at, 'request': 'retry-2', 'query': '找 小跑车',
                          'facts': deepcopy(FACTS), 'limit': 2, 'continuation': True,
                          'cursor': first['cursor']}
        second = self.desk.lookup(deepcopy(second_message), self.reader)
        self.assertEqual(self.keys(second), ['spot-03', 'spot-04'])

        # 同一页请求键原样重试：返回同一页，台账不推进、不重复登记。
        again = self.desk.lookup(deepcopy(second_message), self.reader)
        self.assertEqual(self.keys(again), self.keys(second))
        self.assertEqual(again['continuation']['delivered_count'], 4)

        # 即使换一个幂等键重提同一游标，也回放该游标对应的页而不是再交一批。
        cursor_replay = self.seek('retry-2-alt', limit=2, cursor=first['cursor'])
        self.assertEqual(self.keys(cursor_replay), ['spot-03', 'spot-04'])

        third = self.seek('retry-3', limit=2, cursor=second['cursor'])
        self.assertEqual(self.keys(third), ['spot-05', 'spot-06'])
        self.assertFalse(third['has_more'])
        delivered = self.keys(first) + self.keys(second) + self.keys(third)
        self.assertEqual(len(delivered), len(set(delivered)))
        self.assertEqual(set(delivered), {f'spot-{i:02d}' for i in range(1, 7)})

    def test_power_loss_and_deactivation_invalidate_old_rank_immediately(self):
        self.install_spots([spot(f'spot-{i:02d}') for i in range(1, 10)])
        first = self.seek('live-1', limit=2)
        self.assertEqual(self.keys(first), ['spot-01', 'spot-02'])

        # 初页之后，spot-03 的新观测显示电量跌破保底（掉电越界）。
        self.desk.update({'event': 'power-drop-03', 'target': 'spot-03', 'revision': 1,
                          'kind': 'reading', 'at': self.at + 10,
                          'data': {'schema': 'battery-v2', 'epoch': 1, 'charge_fraction': 0.05}})
        second = self.seek('live-2', limit=2, cursor=first['cursor'], at=self.at + 30)
        self.assertEqual(self.keys(second), ['spot-04', 'spot-05'])
        self.assertNotIn('spot-03', self.keys(second))
        self.assertGreaterEqual(second['filters'].get('RANGE_SHORT', 0), 1)
        self.assertEqual(second['metrics']['considered'],
                         second['metrics']['eligible'] + second['metrics']['withheld'])

        # 随后尚未交出的 spot-06 被停用（检修拉黑），它的旧排位立即失效重算。
        self.desk.update({'event': 'maintenance-block-06', 'target': 'spot-06', 'revision': 1,
                          'kind': 'block', 'at': self.at + 40, 'data': {}})
        third = self.seek('live-3', limit=2, cursor=second['cursor'], at=self.at + 60)
        self.assertEqual(self.keys(third), ['spot-07', 'spot-08'])
        self.assertNotIn('spot-06', self.keys(third))
        self.assertEqual(third['metrics']['considered'],
                         third['metrics']['eligible'] + third['metrics']['withheld'])

        fourth = self.seek('live-4', limit=2, cursor=third['cursor'], at=self.at + 90)
        self.assertEqual(self.keys(fourth), ['spot-09'])
        self.assertFalse(fourth['has_more'])

        delivered = self.keys(first) + self.keys(second) + self.keys(third) + self.keys(fourth)
        self.assertEqual(len(delivered), len(set(delivered)))
        self.assertNotIn('spot-03', delivered)
        self.assertNotIn('spot-06', delivered)
        self.assertEqual(set(delivered),
                         {'spot-01', 'spot-02', 'spot-04', 'spot-05',
                          'spot-07', 'spot-08', 'spot-09'})

    def test_newly_charged_published_and_resumed_carts_are_visible_in_time(self):
        rows = [spot(f'cart-{i:02d}') for i in range(1, 7)]
        rows.append(spot('cart-maint'))
        self.install_spots(rows)
        # cart-maint  initially under maintenance (blocked) and thus out of recall.
        self.desk.update({'event': 'maint-block', 'target': 'cart-maint', 'revision': 1,
                          'kind': 'block', 'at': self.at, 'data': {}})

        first = self.seek('fresh-1', limit=2)
        self.assertEqual(self.keys(first), ['cart-01', 'cart-02'])
        self.assertNotIn('cart-maint', self.keys(first))

        # 续查途中：一辆刚充满的高余量新车发布上线，检修车解除停用。
        fresh = spot('cart-fresh', capacity=500.0, charge=100.0, wh_km=5.0,
                     guaranteed=20.0, cycles=1)
        self.desk.stage({'batch': 'fresh-arrival', 'rows': [fresh]})
        self.desk.release({'expected': 1, 'batch': 'fresh-arrival', 'aliases': ALIASES,
                           'at': self.at + 10})
        self.desk.update({'event': 'maint-resume', 'target': 'cart-maint', 'revision': 1,
                          'kind': 'resume', 'at': self.at + 20, 'data': {}})

        second = self.seek('fresh-2', limit=2, cursor=first['cursor'], at=self.at + 30)
        self.assertIn('cart-fresh', self.keys(second))
        self.assertEqual(len(set(self.keys(second)) & set(self.keys(first))), 0)

        pages = self.drain(second, prefix='fresh-drain', at_base=self.at + 40)
        delivered = self.keys(first) + [key for page in pages for key in self.keys(page)]
        self.assertEqual(len(delivered), len(set(delivered)))
        self.assertEqual(set(delivered),
                         {f'cart-{i:02d}' for i in range(1, 7)} | {'cart-maint', 'cart-fresh'})

    def test_client_reported_seen_numbers_are_excluded_from_first_page(self):
        self.install_spots([spot(f'spot-{i:02d}') for i in range(1, 8)])
        page = self.seek('seen-1', limit=3,
                         seen=['spot-01', 'spot-02'], continuation=False)
        # 携带 seen 即进入续查模式：客户端上报的前页编号直接排除。
        self.assertEqual(self.keys(page), ['spot-03', 'spot-04', 'spot-05'])
        following = self.seek('seen-2', limit=3, cursor=page['cursor'])
        self.assertEqual(self.keys(following), ['spot-06', 'spot-07'])
        self.assertFalse(following['has_more'])

    def test_continuation_is_isolated_per_identity_and_requirement(self):
        self.install_spots([spot(f'spot-{i:02d}') for i in range(1, 5)])
        alice = principal('reader', 'alice-reader')
        first = self.desk.lookup(
            {'at': self.at, 'request': 'alice-1', 'query': '找 小跑车',
             'facts': deepcopy(FACTS), 'limit': 2, 'continuation': True}, alice)
        self.assertEqual(self.keys(first), ['spot-01', 'spot-02'])

        # 另一个身份不能引用别人的续查游标。
        with self.assertRaisesRegex(Problem, 'CONTINUATION_NOT_FOUND'):
            self.seek('bob-1', limit=2, cursor=first['cursor'])

        # 同一游标绑定的需求改变（电量事实不同）时拒绝串单。
        with self.assertRaisesRegex(Problem, 'CONTINUATION_REQUIREMENT_CHANGED'):
            self.desk.lookup(
                {'at': self.at, 'request': 'alice-changed', 'query': '找 小跑车',
                 'facts': {**FACTS, 'distance_km': 9.0}, 'limit': 2,
                 'cursor': first['cursor']}, alice)

        # 原身份、原需求仍可继续。
        second = self.desk.lookup(
            {'at': self.at, 'request': 'alice-2', 'query': '找 小跑车',
             'facts': deepcopy(FACTS), 'limit': 2, 'cursor': first['cursor']}, alice)
        self.assertEqual(self.keys(second), ['spot-03', 'spot-04'])

    def test_continuation_ledger_survives_desk_restart(self):
        self.install_spots([spot(f'spot-{i:02d}') for i in range(1, 7)])
        first = self.seek('restart-1', limit=2)
        restarted = Desk(self.path)
        second = restarted.lookup(
            {'at': self.at, 'request': 'restart-2', 'query': '找 小跑车',
             'facts': deepcopy(FACTS), 'limit': 2, 'cursor': first['cursor']}, self.reader)
        self.assertEqual(self.keys(second), ['spot-03', 'spot-04'])
        third = restarted.lookup(
            {'at': self.at, 'request': 'restart-3', 'query': '找 小跑车',
             'facts': deepcopy(FACTS), 'limit': 2, 'cursor': second['cursor']}, self.reader)
        self.assertEqual(self.keys(third), ['spot-05', 'spot-06'])
        self.assertFalse(third['has_more'])

    def test_http_borrow_route_and_dedicated_continue_routes(self):
        self.install_spots([spot(f'spot-{i:02d}') for i in range(1, 7)])
        payload = {'at': self.at, 'request': 'http-seq-1', 'query': '找 小跑车',
                   'facts': deepcopy(FACTS), 'limit': 2, 'continuation': True}
        status, first = dispatch(self.desk, 'POST', ROUTE, payload)
        self.assertEqual(status, 200)
        self.assertEqual(self.keys(first), ['spot-01', 'spot-02'])

        status, second = dispatch(self.desk, 'POST', ROUTE,
                                 {**payload, 'request': 'http-seq-2', 'cursor': first['cursor']})
        self.assertEqual(status, 200)
        self.assertEqual(self.keys(second), ['spot-03', 'spot-04'])

        status, third = dispatch(self.desk, 'POST', ROUTE + '/continue',
                                 {**payload, 'request': 'http-seq-3', 'cursor': second['cursor']})
        self.assertEqual(status, 200)
        self.assertEqual(self.keys(third), ['spot-05', 'spot-06'])
        self.assertFalse(third['has_more'])

        status, routes = dispatch(self.desk, 'GET', '/routes')
        self.assertEqual(status, 200)
        self.assertIn('POST ' + ROUTE + '/continue', routes['reads'])
        self.assertIn('POST /api/continuation', routes['reads'])

        # 匿名读者沿用只读权限也可以续查。
        status, anonymous = dispatch(self.desk, 'POST', ROUTE,
                                     {**payload, 'request': 'http-anon'})
        self.assertEqual(status, 200)
        self.assertEqual(self.keys(anonymous), ['spot-01', 'spot-02'])

    def test_desk_continuation_method_aliases_share_the_ledger(self):
        self.install_spots([spot(f'spot-{i:02d}') for i in range(1, 5)])
        message = {'at': self.at, 'request': 'alias-1', 'query': '找 小跑车',
                   'facts': deepcopy(FACTS), 'limit': 2, 'continuation': True}
        first = self.desk.continue_search(message, self.reader)
        self.assertEqual(self.keys(first), ['spot-01', 'spot-02'])
        second = self.desk.paginate({**message, 'request': 'alias-2', 'cursor': first['cursor']},
                                    self.reader)
        self.assertEqual(self.keys(second), ['spot-03', 'spot-04'])

    def test_nested_pagination_block_and_token_aliases_are_accepted(self):
        self.install_spots([spot(f'spot-{i:02d}') for i in range(1, 7)])
        first = self.desk.lookup(
            {'at': self.at, 'request': 'nested-1', 'query': '找 小跑车',
             'facts': deepcopy(FACTS), 'pagination': {'page_size': 2}}, self.reader)
        self.assertEqual(self.keys(first), ['spot-01', 'spot-02'])
        self.assertEqual(first['page_size'], 2)
        # 响应同时提供多种游标字段名，客户端可任选其一回传。
        token = first['continue_token'] or first['next_page_token'] or first['token']
        self.assertIsNotNone(token)
        second = self.desk.lookup(
            {'at': self.at, 'request': 'nested-2', 'query': '找 小跑车',
             'facts': deepcopy(FACTS), 'limit': 2,
             'paging': {'cursor': token}}, self.reader)
        self.assertEqual(self.keys(second), ['spot-03', 'spot-04'])
        third = self.desk.lookup(
            {'at': self.at, 'request': 'nested-3', 'query': '找 小跑车',
             'facts': deepcopy(FACTS), 'limit': 2, 'resume_token': second['resume_token']},
            self.reader)
        self.assertEqual(self.keys(third), ['spot-05', 'spot-06'])
        self.assertFalse(third['has_more'])
