package cn.javastack.springboot.payment.notify;

public record EventDTO(long id, String eventId, String type, String orderNo, String status, int attempts) {
}
