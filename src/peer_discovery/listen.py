import logging
import socket
import threading

from common.message import decode_message
from config import PEER_TIMEOUT, UDP_PORT
from peer_discovery.presense_message import validate_presence_message

logger = logging.getLogger(__name__)


def create_listener_socket():
    """
    Tạo socket IPv4 UDP nghe trên cổng discovery ở mọi giao diện mạng.

    :return: Socket UDP đã bind và có timeout để luồng kiểm tra cờ dừng.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", UDP_PORT))
        sock.settimeout(0.2)
        return sock
    except BaseException:
        sock.close()
        raise


def process_received_message(data, source_ip, peer_manager):
    """
    Giải mã gói presence và chuyển thông điệp hợp lệ cho PeerManager.

    :param data: Nội dung gói UDP dạng bytes.
    :param source_ip: Địa chỉ IP nguồn lấy từ recvfrom().
    :param peer_manager: Đối tượng quản lý danh sách peer.
    :return: True nếu đã chuyển gói cho PeerManager, False nếu gói không hợp lệ.
    """
    try:
        message = decode_message(data)
        if not validate_presence_message(message):
            return False
    except (TypeError, ValueError, RecursionError):
        # Includes malformed JSON, invalid UTF-8 and excessively nested JSON.
        return False
    peer_manager.update_peer(message, source_ip)
    return True


class PresenceListener:

    def __init__(self, peer_manager):
        """
        Chuẩn bị socket lắng nghe, cờ dừng và luồng nhận UDP.

        :param peer_manager: Đối tượng tiếp nhận thông tin peer từ gói presence.
        """
        self._peer_manager = peer_manager
        self._stopping = threading.Event()
        self._socket = create_listener_socket()
        self._thread = threading.Thread(
            target=self._run, name="presence-listener", daemon=True
        )

    @property
    def is_running(self):
        """Trả về True nếu luồng nhận còn chạy."""
        return self._thread.is_alive()

    def stop(self):
        """Đặt cờ dừng và chờ luồng nhận kết thúc nếu gọi từ luồng khác."""
        self._stopping.set()
        if threading.current_thread() is not self._thread:
            self._thread.join()

    def _run(self):
        """
        Nhận từng gói UDP và chuyển nội dung cùng IP nguồn cho hàm xử lý.

        Kiểm tra cờ dừng sau mỗi lần chờ và đóng socket khi thoát vòng lặp.
        """
        try:
            while not self._stopping.is_set():
                # Expire peers even when UDP is idle or packets arrive continuously.
                self._peer_manager.cleanup_inactive_peers(timeout=PEER_TIMEOUT)
                try:
                    data, address = self._socket.recvfrom(65535)
                except socket.timeout:
                    continue
                except OSError:
                    if not self._stopping.is_set():
                        logger.warning("UDP listener socket failed", exc_info=True)
                    break
                if self._stopping.is_set():
                    break
                try:
                    process_received_message(data, address[0], self._peer_manager)
                except Exception:
                    logger.exception("Could not update peer from %s", address[0])
        finally:
            self._socket.close()


def start_listener(peer_manager):
    """
    Tạo listener và khởi động luồng nhận gói UDP discovery.

    :param peer_manager: Đối tượng quản lý danh sách peer được phát hiện.
    :return: Đối tượng PresenceListener dùng để theo dõi hoặc dừng luồng nhận.
    """
    listener = PresenceListener(peer_manager)
    try:
        listener._thread.start()
    except BaseException:
        listener._socket.close()
        raise
    return listener
