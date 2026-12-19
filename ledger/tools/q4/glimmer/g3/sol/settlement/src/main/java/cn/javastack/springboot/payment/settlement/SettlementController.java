package cn.javastack.springboot.payment.settlement;

import lombok.RequiredArgsConstructor;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.function.Function;
import java.util.stream.Collectors;

@RestController
@RequiredArgsConstructor
public class SettlementController {

    private final JdbcClient jdbc;

    public record Row(String channel, long count, long amountCents, long feeCents, long refundingCents) {
    }

    public record ChannelLine(String channel, long count, long amountCents, long feeCents, long netCents, long refundingCents) {
    }

    public record Settlement(LocalDate date, String zone, List<ChannelLine> channels, long totalNetCents) {
    }

    @GetMapping("/api/settlements")
    public Settlement daily(@RequestParam LocalDate date, @RequestParam(defaultValue = "UTC") ZoneId zone) {
        LocalDateTime from = utc(date, zone);
        LocalDateTime to = utc(date.plusDays(1), zone);
        Map<String, Row> rows = jdbc.sql("""
                SELECT channel, SUM(CASE WHEN status = 'SUCCESS' THEN 1 ELSE 0 END) AS count,
                       SUM(CASE WHEN status = 'SUCCESS' THEN amount_cents ELSE 0 END) AS amount_cents,
                       SUM(CASE WHEN status = 'SUCCESS' THEN fee_cents ELSE 0 END) AS fee_cents,
                       SUM(CASE WHEN status = 'REFUNDING' THEN amount_cents ELSE 0 END) AS refunding_cents
                FROM t_payment WHERE paid_at >= ? AND paid_at < ? GROUP BY channel""").params(from, to).query(Row.class).stream()
                .collect(Collectors.toMap(Row::channel, Function.identity()));
        List<ChannelLine> lines = new ArrayList<>();
        long net = 0;
        for (String channel : List.of("ALIPAY", "BANK_CARD", "WECHAT")) {
            Row r = rows.getOrDefault(channel, new Row(channel, 0, 0, 0, 0));
            lines.add(new ChannelLine(channel, r.count(), r.amountCents(), r.feeCents(), r.amountCents() - r.feeCents(), r.refundingCents()));
            net += r.amountCents() - r.feeCents();
        }
        return new Settlement(date, zone.getId(), lines, net);
    }

    private static LocalDateTime utc(LocalDate date, ZoneId zone) {
        return LocalDateTime.ofInstant(date.atStartOfDay(zone).toInstant(), ZoneOffset.UTC);
    }

}
