# -*- coding: utf-8 -*-
# Copyright (c) 2025 relakkes@gmail.com
#
# This file is part of MediaCrawler project.
# Repository: https://github.com/NanmiCoder/MediaCrawler/blob/main/media_platform/bilibili/client.py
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

# -*- coding: utf-8 -*-
# @Author  : relakkes@gmail.com
# @Time    : 2023/12/2 18:44
# @Desc    : bilibili request client
import asyncio
import json
import random
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple, Union
from urllib.parse import urlencode

import httpx

# 最大视频下载大小限制（300MB），超过此大小则跳过下载
MAX_VIDEO_SIZE = 300 * 1024 * 1024

from base.base_crawler import AbstractApiClient
from proxy.proxy_mixin import ProxyRefreshMixin
from tools import utils
from tools.httpx_util import make_async_client
from playwright.async_api import BrowserContext, Page

import config

if TYPE_CHECKING:
    from proxy.proxy_ip_pool import ProxyIpPool

from .exception import DataFetchError
from .field import CommentOrderType, SearchOrderType
from .help import BilibiliSign


class BilibiliClient(AbstractApiClient, ProxyRefreshMixin):

    def __init__(
        self,
        timeout=60,  # For media crawling, Bilibili long videos need a longer timeout
        proxy=None,
        *,
        headers: Dict[str, str],
        playwright_page: Page,
        cookie_dict: Dict[str, str],
        proxy_ip_pool: Optional["ProxyIpPool"] = None,
    ):
        self.proxy = proxy
        self.timeout = timeout
        self.headers = headers
        self._host = "https://api.bilibili.com"
        self.playwright_page = playwright_page
        self.cookie_dict = cookie_dict
        # Initialize proxy pool (from ProxyRefreshMixin)
        self.init_proxy_pool(proxy_ip_pool)

    async def request(self, method, url, **kwargs) -> Any:
        # Check if proxy has expired before each request
        await self._refresh_proxy_if_expired()

        async with make_async_client(proxy=self.proxy) as client:
            response = await client.request(method, url, timeout=self.timeout, **kwargs)
        try:
            data: Dict = response.json()
        except json.JSONDecodeError:
            utils.logger.error(f"[BilibiliClient.request] Failed to decode JSON from response. status_code: {response.status_code}, response_text: {response.text}")
            raise DataFetchError(f"Failed to decode JSON, content: {response.text}")
        if data.get("code") != 0:
            raise DataFetchError(data.get("message", "unkonw error"))
        else:
            return data.get("data", {})

    async def pre_request_data(self, req_data: Dict) -> Dict:
        """
        Send request to sign request parameters
        Need to get wbi_img_urls parameter from localStorage, value as follows:
        https://i0.hdslb.com/bfs/wbi/7cd084941338484aae1ad9425b84077c.png-https://i0.hdslb.com/bfs/wbi/4932caff0ff746eab6f01bf08b70ac45.png
        :param req_data:
        :return:
        """
        if not req_data:
            return {}
        img_key, sub_key = await self.get_wbi_keys()
        return BilibiliSign(img_key, sub_key).sign(req_data)

    async def get_wbi_keys(self) -> Tuple[str, str]:
        """
        Get the latest img_key and sub_key
        :return:
        """
        local_storage = await self.playwright_page.evaluate("() => window.localStorage")
        wbi_img_urls = local_storage.get("wbi_img_urls", "")
        if not wbi_img_urls:
            img_url_from_storage = local_storage.get("wbi_img_url")
            sub_url_from_storage = local_storage.get("wbi_sub_url")
            if img_url_from_storage and sub_url_from_storage:
                wbi_img_urls = f"{img_url_from_storage}-{sub_url_from_storage}"
        if wbi_img_urls and "-" in wbi_img_urls:
            img_url, sub_url = wbi_img_urls.split("-")
        else:
            resp = await self.request(method="GET", url=self._host + "/x/web-interface/nav")
            img_url: str = resp['wbi_img']['img_url']
            sub_url: str = resp['wbi_img']['sub_url']
        img_key = img_url.rsplit('/', 1)[1].split('.')[0]
        sub_key = sub_url.rsplit('/', 1)[1].split('.')[0]
        return img_key, sub_key

    async def get(self, uri: str, params=None, enable_params_sign: bool = True) -> Dict:
        final_uri = uri
        if enable_params_sign:
            params = await self.pre_request_data(params)
        if isinstance(params, dict):
            final_uri = (f"{uri}?"
                         f"{urlencode(params)}")
        return await self.request(method="GET", url=f"{self._host}{final_uri}", headers=self.headers)

    async def post(self, uri: str, data: dict) -> Dict:
        data = await self.pre_request_data(data)
        json_str = json.dumps(data, separators=(',', ':'), ensure_ascii=False)
        return await self.request(method="POST", url=f"{self._host}{uri}", data=json_str, headers=self.headers)

    async def pong(self) -> bool:
        """get a note to check if login state is ok"""
        utils.logger.info("[BilibiliClient.pong] Begin pong bilibili...")
        ping_flag = False
        try:
            check_login_uri = "/x/web-interface/nav"
            response = await self.get(check_login_uri)
            if response.get("isLogin"):
                utils.logger.info("[BilibiliClient.pong] Use cache login state get web interface successfull!")
                ping_flag = True
        except Exception as e:
            utils.logger.error(f"[BilibiliClient.pong] Pong bilibili failed: {e}, and try to login again...")
            ping_flag = False
        return ping_flag

    async def update_cookies(self, browser_context: BrowserContext):
        cookie_str, cookie_dict = utils.convert_cookies(await browser_context.cookies())
        self.headers["Cookie"] = cookie_str
        self.cookie_dict = cookie_dict

    async def search_video_by_keyword(
        self,
        keyword: str,
        page: int = 1,
        page_size: int = 20,
        order: SearchOrderType = SearchOrderType.DEFAULT,
        pubtime_begin_s: int = 0,
        pubtime_end_s: int = 0,
    ) -> Dict:
        """
        KuaiShou web search api
        :param keyword: Search keyword
        :param page: Page number for pagination
        :param page_size: Number of items per page
        :param order: Sort order for search results, default is comprehensive sorting
        :param pubtime_begin_s: Publish time start timestamp
        :param pubtime_end_s: Publish time end timestamp
        :return:
        """
        uri = "/x/web-interface/wbi/search/type"
        post_data = {
            "search_type": "video",
            "keyword": keyword,
            "page": page,
            "page_size": page_size,
            "order": order.value,
            "pubtime_begin_s": pubtime_begin_s,
            "pubtime_end_s": pubtime_end_s
        }
        return await self.get(uri, post_data)

    async def get_video_info(self, aid: Union[int, None] = None, bvid: Union[str, None] = None) -> Dict:
        """
        Bilibli web video detail api, choose one parameter between aid and bvid
        :param aid: Video aid
        :param bvid: Video bvid
        :return:
        """
        if not aid and not bvid:
            raise ValueError("Please provide at least one parameter: aid or bvid")

        uri = "/x/web-interface/view/detail"
        params = dict()
        if aid:
            params.update({"aid": aid})
        else:
            params.update({"bvid": bvid})
        return await self.get(uri, params, enable_params_sign=False)

    async def get_video_play_url(self, aid: int, cid: int) -> Dict:
        """
        Bilibli web video play url api
        :param aid: Video aid
        :param cid: cid
        :return:
        """
        if not aid or not cid or aid <= 0 or cid <= 0:
            raise ValueError("aid and cid must exist")
        uri = "/x/player/wbi/playurl"
        qn_value = getattr(config, "BILI_QN", 80)
        params = {
            "avid": aid,
            "cid": cid,
            "qn": qn_value,
            "fourk": 1,
            "fnval": 1,
            "platform": "pc",
        }

        return await self.get(uri, params, enable_params_sign=True)

    async def _simple_download(self, client, url: str, timeout) -> Union[bytes, None]:
        """
        Simple download for small files
        """
        try:
            response = await client.request("GET", url, timeout=timeout, headers=self.headers)
            response.raise_for_status()
            if 200 <= response.status_code < 300:
                return response.content
            utils.logger.error(
                f"[BilibiliClient._simple_download] Unexpected status {response.status_code} for {url}"
            )
            return None
        except httpx.HTTPError as exc:
            utils.logger.error(f"[BilibiliClient._simple_download] {exc.__class__.__name__} for {exc.request.url} - {exc}")
            return None

    async def _download_large_file(self, url: str, chunk_size: int = 5 * 1024 * 1024) -> Union[bytes, None]:
        """
        Download large files using chunked requests with Range header
        :param url: The URL to download
        :param chunk_size: Size of each chunk in bytes (default: 3MB)
        :return: Downloaded file content as bytes or None if failed
        """
        async with make_async_client(proxy=self.proxy, follow_redirects=True) as client:
            timeout = self.timeout
            
            # First, try to get file size with HEAD request
            try:
                head_response = await client.request("HEAD", url, timeout=timeout, headers=self.headers)
                head_response.raise_for_status()
                content_length = int(head_response.headers.get("content-length", 0))
                supports_range = "accept-ranges" in head_response.headers
            except Exception as exc:
                utils.logger.warning(f"[BilibiliClient._download_large_file] HEAD request failed, trying direct download: {exc}")
                return await self._simple_download(client, url, timeout)
            
            if content_length == 0:
                return await self._simple_download(client, url, timeout)
            
            # 已取消视频下载大小限制（原有机制保留，需要恢复时取消下方注释即可）
            # # 如果文件超过最大限制，跳过下载
            # if content_length > MAX_VIDEO_SIZE:
            #     utils.logger.warning(f"[BilibiliClient._download_large_file] File size {content_length / (1024*1024):.2f}MB exceeds max size {MAX_VIDEO_SIZE / (1024*1024):.0f}MB, skipping download")
            #     return None
            
            # 如果文件较小，直接下载
            if content_length < chunk_size:
                return await self._simple_download(client, url, timeout)
            
            # 大文件分块下载
            if not supports_range:
                utils.logger.warning(f"[BilibiliClient._download_large_file] Server does not support range requests, trying direct download")
                return await self._simple_download(client, url, timeout)
            
            utils.logger.info(f"[BilibiliClient._download_large_file] Starting chunked download of {content_length / (1024*1024):.2f}MB file with {chunk_size / (1024*1024):.0f}MB chunks")
            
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
                            await asyncio.sleep(random.uniform(0.5, 1.5))
                        
                        response = await client.request(
                            "GET", url, 
                            headers={**self.headers, "Range": range_header},
                            timeout=timeout, 
                            follow_redirects=True
                        )
                        response.raise_for_status()
                        
                        chunk = response.content
                        if chunk:
                            downloaded_data.extend(chunk)
                            start_byte = end_byte + 1
                            progress = (start_byte / content_length) * 100
                            utils.logger.info(f"[BilibiliClient._download_large_file] Downloaded {start_byte}/{content_length} ({progress:.1f}%)")
                            chunk_downloaded = True
                        else:
                            utils.logger.warning(f"[BilibiliClient._download_large_file] Empty chunk received at offset {start_byte}")
                        break
                    except httpx.HTTPError as exc:
                        if chunk_attempt < chunk_max_retries - 1:
                            delay = chunk_base_delay * (2 ** chunk_attempt) + random.random()
                            utils.logger.warning(f"[BilibiliClient._download_large_file] Chunk {start_byte}-{end_byte} failed, retrying in {delay:.1f}s (attempt {chunk_attempt + 1}/{chunk_max_retries})")
                            await asyncio.sleep(delay)
                            continue
                        utils.logger.error(f"[BilibiliClient._download_large_file] Chunk {start_byte}-{end_byte} failed after {chunk_max_retries} attempts: {exc}")
                        raise
                    except Exception as exc:
                        if chunk_attempt < chunk_max_retries - 1:
                            delay = chunk_base_delay * (2 ** chunk_attempt) + random.random()
                            utils.logger.warning(f"[BilibiliClient._download_large_file] Chunk {start_byte}-{end_byte} unexpected error, retrying in {delay:.1f}s (attempt {chunk_attempt + 1}/{chunk_max_retries})")
                            await asyncio.sleep(delay)
                            continue
                        utils.logger.error(f"[BilibiliClient._download_large_file] Chunk {start_byte}-{end_byte} unexpected error after {chunk_max_retries} attempts: {exc}")
                        raise
                
                if not chunk_downloaded:
                    break
            
            if len(downloaded_data) == content_length:
                utils.logger.info(f"[BilibiliClient._download_large_file] Download completed successfully")
                return bytes(downloaded_data)
            else:
                utils.logger.error(f"[BilibiliClient._download_large_file] Download incomplete: expected {content_length} bytes, got {len(downloaded_data)}")
                return None

    async def get_video_media(self, url: str) -> Union[bytes, None]:
        """
        Download video media with support for large file chunked downloading
        :param url: Video URL to download
        :return: Video content as bytes or None if failed
        """
        try:
            return await self._download_large_file(url)
        except Exception as exc:
            utils.logger.error(f"[BilibiliClient.get_video_media] Failed to download video: {exc}")
            return None

    async def get_video_comments(
        self,
        video_id: str,
        order_mode: CommentOrderType = CommentOrderType.DEFAULT,
        next: int = 0,
    ) -> Dict:
        """get video comments
        :param video_id: Video ID
        :param order_mode: Sort order
        :param next: Comment page selection
        :return:
        """
        uri = "/x/v2/reply/wbi/main"
        post_data = {"oid": video_id, "mode": order_mode.value, "type": 1, "ps": 20, "next": next}
        return await self.get(uri, post_data)

    async def get_video_all_comments(
        self,
        video_id: str,
        crawl_interval: float = 1.0,
        is_fetch_sub_comments=False,
        callback: Optional[Callable] = None,
        max_count: int = 10,
    ):
        """
        get video all comments include sub comments
        :param video_id:
        :param crawl_interval:
        :param is_fetch_sub_comments:
        :param callback:
        max_count: Maximum number of comments to crawl per note

        :return:
        """
        result = []
        is_end = False
        next_page = 0
        max_retries = 3
        total_fetched = 0
        while not is_end and total_fetched < max_count:
            comments_res = None
            for attempt in range(max_retries):
                try:
                    comments_res = await self.get_video_comments(video_id, CommentOrderType.DEFAULT, next_page)
                    break  # Success
                except DataFetchError as e:
                    if attempt < max_retries - 1:
                        delay = 5 * (2**attempt) + random.uniform(0, 1)
                        utils.logger.warning(f"[BilibiliClient.get_video_all_comments] Retrying video_id {video_id} in {delay:.2f}s... (Attempt {attempt + 1}/{max_retries})")
                        await asyncio.sleep(delay)
                    else:
                        utils.logger.error(f"[BilibiliClient.get_video_all_comments] Max retries reached for video_id: {video_id}. Skipping comments. Error: {e}")
                        is_end = True
                        break
            if not comments_res:
                break

            cursor_info: Dict = comments_res.get("cursor")
            if not cursor_info:
                utils.logger.warning(f"[BilibiliClient.get_video_all_comments] Could not find 'cursor' in response for video_id: {video_id}. Skipping.")
                break

            comment_list: List[Dict] = comments_res.get("replies", [])
            # 确保 comment_list 不是 None
            if comment_list is None:
                comment_list = []

            # Check if is_end and next exist
            if "is_end" not in cursor_info or "next" not in cursor_info:
                utils.logger.warning(f"[BilibiliClient.get_video_all_comments] 'is_end' or 'next' not in cursor for video_id: {video_id}. Assuming end of comments.")
                is_end = True
            else:
                is_end = cursor_info.get("is_end")
                next_page = cursor_info.get("next")

            if not isinstance(is_end, bool):
                utils.logger.warning(f"[BilibiliClient.get_video_all_comments] 'is_end' is not a boolean for video_id: {video_id}. Assuming end of comments.")
                is_end = True
            if comment_list and total_fetched + len(comment_list) > max_count:
                comment_list = comment_list[:max_count - total_fetched]
            if is_fetch_sub_comments and comment_list:
                remaining = max_count - total_fetched - len(comment_list)
                comments_with_sub = [c for c in comment_list if c.get("rcount", 0) > 0]
                for comment in comments_with_sub:
                    if remaining <= 0:
                        break
                    comment_id = comment['rpid']
                    sub_max = max(1, remaining // max(1, len(comments_with_sub)))
                    sub_count = await self.get_video_all_level_two_comments(video_id, comment_id, CommentOrderType.DEFAULT, 10, crawl_interval, callback, max_count=sub_max)
                    remaining -= sub_count
                    total_fetched += sub_count
            if callback and comment_list:
                await callback(video_id, comment_list)
            await asyncio.sleep(crawl_interval)
            if comment_list:
                total_fetched += len(comment_list)
            if not is_fetch_sub_comments:
                if comment_list:
                    result.extend(comment_list)
                continue
        return result

    async def get_video_all_level_two_comments(
        self,
        video_id: str,
        level_one_comment_id: int,
        order_mode: CommentOrderType,
        ps: int = 10,
        crawl_interval: float = 1.0,
        callback: Optional[Callable] = None,
        max_count: int = 10,
    ) -> int:
        """
        get video all level two comments for a level one comment
        :param video_id: Video ID
        :param level_one_comment_id: Level one comment ID
        :param order_mode:
        :param ps: Number of comments per page
        :param crawl_interval:
        :param callback:
        :param max_count: Maximum number of level 2 comments to crawl
        :return:
        """

        pn = 1
        total_fetched = 0
        while total_fetched < max_count:
            result = await self.get_video_level_two_comments(video_id, level_one_comment_id, pn, ps, order_mode)
            comment_list: List[Dict] = result.get("replies", [])
            # 确保 comment_list 不是 None
            if comment_list is None:
                comment_list = []
            if not comment_list:
                break
            if total_fetched + len(comment_list) > max_count:
                comment_list = comment_list[:max_count - total_fetched]
            if callback and comment_list:
                await callback(video_id, comment_list)
            await asyncio.sleep(crawl_interval)
            total_fetched += len(comment_list)
            # 安全获取 page 信息
            page_info = result.get("page", {})
            if page_info and int(page_info.get("count", 0)) <= pn * ps:
                break

            pn += 1

        return total_fetched

    async def get_video_level_two_comments(
        self,
        video_id: str,
        level_one_comment_id: int,
        pn: int,
        ps: int,
        order_mode: CommentOrderType,
    ) -> Dict:
        """get video level two comments
        :param video_id: Video ID
        :param level_one_comment_id: Level one comment ID
        :param order_mode: Sort order

        :return:
        """
        uri = "/x/v2/reply/reply"
        post_data = {
            "oid": video_id,
            "mode": order_mode.value,
            "type": 1,
            "ps": ps,
            "pn": pn,
            "root": level_one_comment_id,
        }
        result = await self.get(uri, post_data)
        return result

    async def get_creator_videos(self, creator_id: str, pn: int, ps: int = 30, order_mode: SearchOrderType = SearchOrderType.LAST_PUBLISH) -> Dict:
        """get all videos for a creator
        :param creator_id: Creator ID
        :param pn: Page number
        :param ps: Number of videos per page
        :param order_mode: Sort order

        :return:
        """
        uri = "/x/space/wbi/arc/search"
        post_data = {
            "mid": creator_id,
            "pn": pn,
            "ps": ps,
            "order": order_mode,
        }
        return await self.get(uri, post_data)

    async def get_creator_info(self, creator_id: int) -> Dict:
        """
        get creator info
        :param creator_id: Creator ID
        """
        uri = "/x/space/wbi/acc/info"
        post_data = {
            "mid": creator_id,
        }
        return await self.get(uri, post_data)

    async def get_creator_fans(
        self,
        creator_id: int,
        pn: int,
        ps: int = 24,
    ) -> Dict:
        """
        get creator fans
        :param creator_id: Creator ID
        :param pn: Start page number
        :param ps: Number of items per page
        :return:
        """
        uri = "/x/relation/fans"
        post_data = {
            'vmid': creator_id,
            "pn": pn,
            "ps": ps,
            "gaia_source": "main_web",
        }
        return await self.get(uri, post_data)

    async def get_creator_followings(
        self,
        creator_id: int,
        pn: int,
        ps: int = 24,
    ) -> Dict:
        """
        get creator followings
        :param creator_id: Creator ID
        :param pn: Start page number
        :param ps: Number of items per page
        :return:
        """
        uri = "/x/relation/followings"
        post_data = {
            "vmid": creator_id,
            "pn": pn,
            "ps": ps,
            "gaia_source": "main_web",
        }
        return await self.get(uri, post_data)

    async def get_creator_dynamics(self, creator_id: int, offset: str = ""):
        """
        get creator comments
        :param creator_id: Creator ID
        :param offset: Parameter required for sending request
        :return:
        """
        uri = "/x/polymer/web-dynamic/v1/feed/space"
        post_data = {
            "offset": offset,
            "host_mid": creator_id,
            "platform": "web",
        }

        return await self.get(uri, post_data)

    async def get_creator_all_fans(
        self,
        creator_info: Dict,
        crawl_interval: float = 1.0,
        callback: Optional[Callable] = None,
        max_count: int = 100,
    ) -> List:
        """
        get creator all fans
        :param creator_info:
        :param crawl_interval:
        :param callback:
        :param max_count: Maximum number of fans to crawl for a creator

        :return: List of creator fans
        """
        creator_id = creator_info["id"]
        result = []
        pn = config.START_CONTACTS_PAGE
        while len(result) < max_count:
            fans_res: Dict = await self.get_creator_fans(creator_id, pn=pn)
            fans_list: List[Dict] = fans_res.get("list", [])

            pn += 1
            if len(result) + len(fans_list) > max_count:
                fans_list = fans_list[:max_count - len(result)]
            if callback:  # If there is a callback function, execute it
                await callback(creator_info, fans_list)
            await asyncio.sleep(crawl_interval)
            if not fans_list:
                break
            result.extend(fans_list)
        return result

    async def get_creator_all_followings(
        self,
        creator_info: Dict,
        crawl_interval: float = 1.0,
        callback: Optional[Callable] = None,
        max_count: int = 100,
    ) -> List:
        """
        get creator all followings
        :param creator_info:
        :param crawl_interval:
        :param callback:
        :param max_count: Maximum number of followings to crawl for a creator

        :return: List of creator followings
        """
        creator_id = creator_info["id"]
        result = []
        pn = config.START_CONTACTS_PAGE
        while len(result) < max_count:
            followings_res: Dict = await self.get_creator_followings(creator_id, pn=pn)
            followings_list: List[Dict] = followings_res.get("list", [])

            pn += 1
            if len(result) + len(followings_list) > max_count:
                followings_list = followings_list[:max_count - len(result)]
            if callback:  # If there is a callback function, execute it
                await callback(creator_info, followings_list)
            await asyncio.sleep(crawl_interval)
            if not followings_list:
                break
            result.extend(followings_list)
        return result

    async def get_creator_all_dynamics(
        self,
        creator_info: Dict,
        crawl_interval: float = 1.0,
        callback: Optional[Callable] = None,
        max_count: int = 20,
    ) -> List:
        """
        get creator all followings
        :param creator_info:
        :param crawl_interval:
        :param callback:
        :param max_count: Maximum number of dynamics to crawl for a creator

        :return: List of creator dynamics
        """
        creator_id = creator_info["id"]
        result = []
        offset = ""
        has_more = True
        while has_more and len(result) < max_count:
            dynamics_res = await self.get_creator_dynamics(creator_id, offset)
            dynamics_list: List[Dict] = dynamics_res["items"]
            has_more = dynamics_res["has_more"]
            offset = dynamics_res["offset"]
            if len(result) + len(dynamics_list) > max_count:
                dynamics_list = dynamics_list[:max_count - len(result)]
            if callback:
                await callback(creator_info, dynamics_list)
            await asyncio.sleep(crawl_interval)
            result.extend(dynamics_list)
        return result
