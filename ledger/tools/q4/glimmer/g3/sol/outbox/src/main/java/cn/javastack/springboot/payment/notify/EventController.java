package cn.javastack.springboot.payment.notify;

import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequiredArgsConstructor
public class EventController {

    private final OrderEventService eventService;

    @GetMapping("/api/events")
    public List<EventDTO> list(@RequestParam String orderNo) {
        return eventService.list(orderNo);
    }

}
