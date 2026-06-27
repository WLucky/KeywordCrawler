# -*- coding: utf-8 -*-
# Copyright (c) 2025 relakkes@gmail.com
#
# This file is part of MediaCrawler project.
# Repository: https://github.com/NanmiCoder/MediaCrawler/blob/main/media_platform/douyin/client.py
# GitHub: https://github.com/NanmiCoder
# Licensed under NON-COMMERCIAL LEARNING LICENSE 1.1
#

# 声明：本代码仅供学习和研究目的使用。使用者应遵守以下原则：
# 1. 不得用于任何商业用途。
# 2. 使用时应遵守目标平台的使用条款和robots.txt规则。
# 3. 不得进行大规模爬取或对平台造成运营干扰。
# 4. 应合理控制请求频率，避免给目标平台带来不必要的负担。
# 5. 不得用于任何非法或不当的用途。
#
# 详细许可条款请参阅项目根目录下的LICENSE文件。
# 使用本代码即表示您同意遵守上述原则和LICENSE中的所有条款。

import asyncio
import copy
import json
import random
import urllib.parse
from typing import TYPE_CHECKING, Any, Callable, Dict, Union, Optional

import httpx
from playwright.async_api import BrowserContext, Page

# 最大视频下载大小限制（300MB），超过此大小则跳过下载
MAX_VIDEO_SIZE = 300 * 1024 * 1024

from base.base_crawler import AbstractApiClient
from proxy.proxy_mixin import ProxyRefreshMixin
from tools import utils
from tools.httpx_util import make_async_client
from var import request_keyword_var

if TYPE_CHECKING:
    from proxy.proxy_ip_pool import ProxyIpPool

from .exception import *
from .field import *
from .help import *


class DouYinClient(AbstractApiClient, ProxyRefreshMixin):

    def __init__(
        self,
        timeout=60,  # If the crawl media option is turned on, Douyin’s short videos will require a longer timeout.
        proxy=None,
        *,
        headers: Dict,
        playwright_page: Optional[Page],
        cookie_dict: Dict,
        proxy_ip_pool: Optional["ProxyIpPool"] = None,
    ):
        self.proxy = proxy
        self.timeout = timeout
        self.headers = headers
        self._host = "https://www.douyin.com"
        self.playwright_page = playwright_page
        self.cookie_dict = cookie_dict
        # Initialize proxy pool (from ProxyRefreshMixin)
        self.init_proxy_pool(proxy_ip_pool)

    async def __process_req_params(
        self,
        uri: str,
        params: Optional[Dict] = None,
        headers: Optional[Dict] = None,
        request_method="GET",
    ):

        if not params:
            return
        headers = headers or self.headers
        local_storage: Dict = await self.playwright_page.evaluate("() => window.localStorage")  # type: ignore
        common_params = {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "version_code": "190600",
            "version_name": "19.6.0",
            "update_version_code": "170400",
            "pc_client_type": "1",
            "cookie_enabled": "true",
            "browser_language": "zh-CN",
            "browser_platform": "MacIntel",
            "browser_name": "Chrome",
            "browser_version": "125.0.0.0",
            "browser_online": "true",
            "engine_name": "Blink",
            "os_name": "Mac OS",
            "os_version": "10.15.7",
            "cpu_core_num": "8",
            "device_memory": "8",
            "engine_version": "109.0",
            "platform": "PC",
            "screen_width": "2560",
            "screen_height": "1440",
            'effective_type': '4g',
            "round_trip_time": "50",
            "webid": get_web_id(),
            "msToken": local_storage.get("xmst"),
        }
        params.update(common_params)
        query_string = urllib.parse.urlencode(params)

        # 20240927 a-bogus update (JS version)
        post_data = {}
        if request_method == "POST":
            post_data = params

        if "/v1/web/general/search" not in uri:
            a_bogus = await get_a_bogus(uri, query_string, post_data, headers["User-Agent"], self.playwright_page)
            params["a_bogus"] = a_bogus

    async def request(self, method, url, **kwargs):
        # Check whether the proxy has expired before each request
        await self._refresh_proxy_if_expired()

        async with make_async_client(proxy=self.proxy) as client:
            response = await client.request(method, url, timeout=self.timeout, **kwargs)
        try:
            if response.text == "" or response.text == "blocked":
                utils.logger.error(f"request params incrr, response.text: {response.text}")
                raise Exception("account blocked")
            return response.json()
        except Exception as e:
            raise DataFetchError(f"{e}, {response.text}")

    async def get(self, uri: str, params: Optional[Dict] = None, headers: Optional[Dict] = None):
        """
        GET请求
        """
        await self.__process_req_params(uri, params, headers)
        headers = headers or self.headers
        return await self.request(method="GET", url=f"{self._host}{uri}", params=params, headers=headers)

    async def post(self, uri: str, data: dict, headers: Optional[Dict] = None):
        await self.__process_req_params(uri, data, headers)
        headers = headers or self.headers
        return await self.request(method="POST", url=f"{self._host}{uri}", data=data, headers=headers)

    async def pong(self, browser_context: BrowserContext) -> bool:
        local_storage = await self.playwright_page.evaluate("() => window.localStorage")
        if local_storage.get("HasUserLogin", "") == "1":
            return True

        _, cookie_dict = utils.convert_cookies(await browser_context.cookies())
        return cookie_dict.get("LOGIN_STATUS") == "1"

    async def update_cookies(self, browser_context: BrowserContext):
        cookie_str, cookie_dict = utils.convert_cookies(await browser_context.cookies())
        self.headers["Cookie"] = cookie_str
        self.cookie_dict = cookie_dict

    async def search_info_by_keyword(
        self,
        keyword: str,
        offset: int = 0,
        search_channel: SearchChannelType = SearchChannelType.GENERAL,
        sort_type: SearchSortType = SearchSortType.GENERAL,
        publish_time: PublishTimeType = PublishTimeType.UNLIMITED,
        search_id: str = "",
    ):
        """
        DouYin Web Search API
        :param keyword:
        :param offset:
        :param search_channel:
        :param sort_type:
        :param publish_time: ·
        :param search_id: ·
        :return:
        """
        query_params = {
            'search_channel': search_channel.value,
            'enable_history': '1',
            'keyword': keyword,
            'search_source': 'tab_search',
            'query_correct_type': '1',
            'is_filter_search': '0',
            'from_group_id': '7378810571505847586',
            'offset': offset,
            'count': '15',
            'need_filter_settings': '1',
            'list_type': 'multi',
            'search_id': search_id,
        }
        if sort_type.value != SearchSortType.GENERAL.value or publish_time.value != PublishTimeType.UNLIMITED.value:
            query_params["filter_selected"] = json.dumps({"sort_type": str(sort_type.value), "publish_time": str(publish_time.value)})
            query_params["is_filter_search"] = 1
            query_params["search_source"] = "tab_search"
        referer_url = f"https://www.douyin.com/search/{keyword}?aid=f594bbd9-a0e2-4651-9319-ebe3cb6298c1&type=general"
        headers = copy.copy(self.headers)
        headers["Referer"] = urllib.parse.quote(referer_url, safe=':/')
        return await self.get("/aweme/v1/web/general/search/single/", query_params, headers=headers)

    async def get_video_by_id(self, aweme_id: str) -> Any:
        """
        DouYin Video Detail API
        :param aweme_id:
        :return:
        """
        params = {"aweme_id": aweme_id}
        headers = copy.copy(self.headers)
        del headers["Origin"]
        res = await self.get("/aweme/v1/web/aweme/detail/", params, headers)
        return res.get("aweme_detail", {})

    async def get_aweme_comments(self, aweme_id: str, cursor: int = 0):
        """get note comments

        """
        uri = "/aweme/v1/web/comment/list/"
        params = {"aweme_id": aweme_id, "cursor": cursor, "count": 20, "item_type": 0}
        keywords = request_keyword_var.get()
        referer_url = "https://www.douyin.com/search/" + keywords + '?aid=3a3cec5a-9e27-4040-b6aa-ef548c2c1138&publish_time=0&sort_type=0&source=search_history&type=general'
        headers = copy.copy(self.headers)
        headers["Referer"] = urllib.parse.quote(referer_url, safe=':/')
        return await self.get(uri, params)

    async def get_sub_comments(self, aweme_id: str, comment_id: str, cursor: int = 0):
        """
            获取子评论
        """
        uri = "/aweme/v1/web/comment/list/reply/"
        params = {
            'comment_id': comment_id,
            "cursor": cursor,
            "count": 20,
            "item_type": 0,
            "item_id": aweme_id,
        }
        keywords = request_keyword_var.get()
        referer_url = "https://www.douyin.com/search/" + keywords + '?aid=3a3cec5a-9e27-4040-b6aa-ef548c2c1138&publish_time=0&sort_type=0&source=search_history&type=general'
        headers = copy.copy(self.headers)
        headers["Referer"] = urllib.parse.quote(referer_url, safe=':/')
        return await self.get(uri, params)

    async def get_aweme_all_comments(
        self,
        aweme_id: str,
        crawl_interval: float = 1.0,
        is_fetch_sub_comments=False,
        callback: Optional[Callable] = None,
        max_count: int = 10,
    ):
        """
        获取帖子的所有评论，包括子评论
        :param aweme_id: 帖子ID
        :param crawl_interval: 抓取间隔
        :param is_fetch_sub_comments: 是否抓取子评论
        :param callback: 回调函数，用于处理抓取到的评论
        :param max_count: 一次帖子爬取的最大评论数量
        :return: 评论列表
        """
        result = []
        comments_has_more = 1
        comments_cursor = 0
        total_fetched = 0
        while comments_has_more and total_fetched < max_count:
            comments_res = await self.get_aweme_comments(aweme_id, comments_cursor)
            comments_has_more = comments_res.get("has_more", 0)
            comments_cursor = comments_res.get("cursor", 0)
            comments = comments_res.get("comments", [])
            # 确保 comments 不是 None
            if comments is None:
                comments = []
            if not comments:
                continue
            if total_fetched + len(comments) > max_count:
                comments = comments[:max_count - total_fetched]
            result.extend(comments)
            if callback and comments:
                await callback(aweme_id, comments)

            await asyncio.sleep(crawl_interval)
            total_fetched += len(comments)
            if not is_fetch_sub_comments:
                continue
            remaining = max_count - total_fetched
            for comment in comments:
                if remaining <= 0:
                    break
                reply_comment_total = comment.get("reply_comment_total")

                if reply_comment_total > 0:
                    comment_id = comment.get("cid")
                    sub_comments_has_more = 1
                    sub_comments_cursor = 0

                    while sub_comments_has_more and remaining > 0:
                        sub_comments_res = await self.get_sub_comments(aweme_id, comment_id, sub_comments_cursor)
                        sub_comments_has_more = sub_comments_res.get("has_more", 0)
                        sub_comments_cursor = sub_comments_res.get("cursor", 0)
                        sub_comments = sub_comments_res.get("comments", [])
                        # 确保 sub_comments 不是 None
                        if sub_comments is None:
                            sub_comments = []

                        if not sub_comments:
                            continue
                        if len(sub_comments) > remaining:
                            sub_comments = sub_comments[:remaining]
                        result.extend(sub_comments)
                        if callback and sub_comments:
                            await callback(aweme_id, sub_comments)
                        await asyncio.sleep(crawl_interval)
                        total_fetched += len(sub_comments)
                        remaining -= len(sub_comments)
        return result

    async def get_user_info(self, sec_user_id: str):
        uri = "/aweme/v1/web/user/profile/other/"
        params = {
            "sec_user_id": sec_user_id,
            "publish_video_strategy_type": 2,
            "personal_center_strategy": 1,
        }
        return await self.get(uri, params)

    async def get_user_aweme_posts(self, sec_user_id: str, max_cursor: str = "") -> Dict:
        uri = "/aweme/v1/web/aweme/post/"
        params = {
            "sec_user_id": sec_user_id,
            "count": 18,
            "max_cursor": max_cursor,
            "locate_query": "false",
            "publish_video_strategy_type": 2,
            'verifyFp': 'verify_ma3hrt8n_q2q2HyYA_uLyO_4N6D_BLvX_E2LgoGmkA1BU',
            'fp': 'verify_ma3hrt8n_q2q2HyYA_uLyO_4N6D_BLvX_E2LgoGmkA1BU'
        }
        return await self.get(uri, params)

    async def get_all_user_aweme_posts(self, sec_user_id: str, callback: Optional[Callable] = None):
        posts_has_more = 1
        max_cursor = ""
        result = []
        while posts_has_more == 1:
            aweme_post_res = await self.get_user_aweme_posts(sec_user_id, max_cursor)
            posts_has_more = aweme_post_res.get("has_more", 0)
            max_cursor = aweme_post_res.get("max_cursor")
            aweme_list = aweme_post_res.get("aweme_list") if aweme_post_res.get("aweme_list") else []
            utils.logger.info(f"[DouYinClient.get_all_user_aweme_posts] get sec_user_id:{sec_user_id} video len : {len(aweme_list)}")
            if callback:
                await callback(aweme_list)
            result.extend(aweme_list)
        return result

    async def get_aweme_media(self, url: str) -> Union[bytes, None]:
        max_retries = 3
        base_delay = 2
        chunk_size = 5 * 1024 * 1024  # 3MB 每块（代理限制约4-5MB）
        video_timeout = 60  # 每个块下载超时
        
        for attempt in range(max_retries):
            try:
                result = await self._download_large_file(url, chunk_size, video_timeout)
                if result is not None:
                    return result
                if attempt < max_retries - 1:
                    delay = base_delay * (2 ** attempt) + random.random()
                    utils.logger.warning(f"[DouYinClient.get_aweme_media] Download failed, retrying in {delay:.1f}s (attempt {attempt + 1}/{max_retries})")
                    await asyncio.sleep(delay)
            except Exception as exc:
                if attempt < max_retries - 1:
                    delay = base_delay * (2 ** attempt) + random.random()
                    utils.logger.warning(f"[DouYinClient.get_aweme_media] {exc.__class__.__name__}: {exc}, retrying in {delay:.1f}s (attempt {attempt + 1}/{max_retries})")
                    await asyncio.sleep(delay)
                    continue
                utils.logger.error(f"[DouYinClient.get_aweme_media] {exc.__class__.__name__}: {exc}")
                return None
        
        return None

    async def _download_large_file(self, url: str, chunk_size: int, timeout: int) -> Union[bytes, None]:
        """分块下载大文件，支持断点续传"""
        async with make_async_client(proxy=self.proxy) as client:
            # 先获取文件大小
            try:
                response = await client.request("HEAD", url, timeout=timeout, follow_redirects=True)
                response.raise_for_status()
                content_length = int(response.headers.get("content-length", 0))
                supports_range = response.headers.get("accept-ranges") == "bytes"
            except Exception as exc:
                utils.logger.warning(f"[DouYinClient._download_large_file] HEAD request failed, trying direct download: {exc}")
                return await self._simple_download(client, url, timeout)
            
            if content_length == 0:
                return await self._simple_download(client, url, timeout)
            
            # 如果文件超过最大限制，跳过下载
            if content_length > MAX_VIDEO_SIZE:
                utils.logger.warning(f"[DouYinClient._download_large_file] File size {content_length / (1024*1024):.2f}MB exceeds max size {MAX_VIDEO_SIZE / (1024*1024):.0f}MB, skipping download")
                return None
            
            # 如果文件较小，直接下载
            if content_length < chunk_size:
                return await self._simple_download(client, url, timeout)
            
            # 大文件分块下载
            if not supports_range:
                utils.logger.warning(f"[DouYinClient._download_large_file] Server does not support range requests, trying direct download")
                return await self._simple_download(client, url, timeout)
            
            utils.logger.info(f"[DouYinClient._download_large_file] Starting chunked download of {content_length / (1024*1024):.2f}MB file with {chunk_size / (1024*1024):.0f}MB chunks")
            
            total_chunks = (content_length + chunk_size - 1) // chunk_size
            downloaded_data = bytearray()
            start_byte = 0
            chunk_max_retries = 5  # 单个块最大重试次数
            chunk_base_delay = 1
            
            while start_byte < content_length:
                end_byte = min(start_byte + chunk_size - 1, content_length - 1)
                range_header = f"bytes={start_byte}-{end_byte}"
                chunk_downloaded = False
                
                for chunk_attempt in range(chunk_max_retries):
                    try:
                        # 每个块下载前添加随机延迟，避免触发限流
                        if start_byte > 0:
                            await asyncio.sleep(random.uniform(0.5, 1))
                        
                        response = await client.request(
                            "GET", url, 
                            headers={"Range": range_header},
                            timeout=timeout, 
                            follow_redirects=True
                        )
                        response.raise_for_status()
                        
                        chunk = response.content
                        if chunk:
                            downloaded_data.extend(chunk)
                            start_byte = end_byte + 1
                            progress = (start_byte / content_length) * 100
                            utils.logger.info(f"[DouYinClient._download_large_file] Downloaded {start_byte}/{content_length} ({progress:.1f}%)")
                            chunk_downloaded = True
                        else:
                            utils.logger.warning(f"[DouYinClient._download_large_file] Empty chunk received at offset {start_byte}")
                        break
                    except httpx.HTTPError as exc:
                        if chunk_attempt < chunk_max_retries - 1:
                            delay = chunk_base_delay * (2 ** chunk_attempt) + random.random()
                            utils.logger.warning(f"[DouYinClient._download_large_file] Chunk {start_byte}-{end_byte} failed, retrying in {delay:.1f}s (attempt {chunk_attempt + 1}/{chunk_max_retries})")
                            await asyncio.sleep(delay)
                            continue
                        utils.logger.error(f"[DouYinClient._download_large_file] Chunk {start_byte}-{end_byte} failed after {chunk_max_retries} attempts: {exc}")
                        raise
                    except Exception as exc:
                        if chunk_attempt < chunk_max_retries - 1:
                            delay = chunk_base_delay * (2 ** chunk_attempt) + random.random()
                            utils.logger.warning(f"[DouYinClient._download_large_file] Chunk {start_byte}-{end_byte} unexpected error, retrying in {delay:.1f}s (attempt {chunk_attempt + 1}/{chunk_max_retries})")
                            await asyncio.sleep(delay)
                            continue
                        utils.logger.error(f"[DouYinClient._download_large_file] Chunk {start_byte}-{end_byte} unexpected error after {chunk_max_retries} attempts: {exc}")
                        raise
                
                if not chunk_downloaded:
                    break
            
            if len(downloaded_data) == content_length:
                utils.logger.info(f"[DouYinClient._download_large_file] Download completed successfully")
                return bytes(downloaded_data)
            else:
                utils.logger.error(f"[DouYinClient._download_large_file] Download incomplete: expected {content_length} bytes, got {len(downloaded_data)}")
                return None

    async def _simple_download(self, client, url: str, timeout: int) -> Union[bytes, None]:
        """简单下载（非分块）"""
        try:
            response = await client.request("GET", url, timeout=timeout, follow_redirects=True)
            response.raise_for_status()
            if not response.reason_phrase == "OK":
                utils.logger.error(f"[DouYinClient._simple_download] request {url} err, res:{response.text}")
                return None
            return response.content
        except httpx.HTTPError as exc:
            utils.logger.error(f"[DouYinClient._simple_download] {exc.__class__.__name__} for {getattr(exc, 'request', type('obj', (object,), {'url': url})) and getattr(exc.request, 'url', url)} - {exc}")
            return None

    async def resolve_short_url(self, short_url: str) -> str:
        """
        解析抖音短链接,获取重定向后的真实URL
        Args:
            short_url: 短链接,如 https://v.douyin.com/iF12345ABC/
        Returns:
            重定向后的完整URL
        """
        async with make_async_client(proxy=self.proxy, follow_redirects=False) as client:
            try:
                utils.logger.info(f"[DouYinClient.resolve_short_url] Resolving short URL: {short_url}")
                response = await client.get(short_url, timeout=10)

                # Short links usually return a 302 redirect
                if response.status_code in [301, 302, 303, 307, 308]:
                    redirect_url = response.headers.get("Location", "")
                    utils.logger.info(f"[DouYinClient.resolve_short_url] Resolved to: {redirect_url}")
                    return redirect_url
                else:
                    utils.logger.warning(f"[DouYinClient.resolve_short_url] Unexpected status code: {response.status_code}")
                    return ""
            except Exception as e:
                utils.logger.error(f"[DouYinClient.resolve_short_url] Failed to resolve short URL: {e}")
                return ""
