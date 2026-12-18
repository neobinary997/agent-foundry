package dev.opspilot;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.nio.file.Files;
import java.util.*;

public class SqlReplay {
    public static void main(String[] args) throws Exception {
        if (!SqlReplay.class.desiredAssertionStatus()) throw new AssertionError("Run with -ea");
        var a = SqlShape.of("SELECT status, pg_sleep(0.7) FROM orders WHERE id = 345");
        assert a.equals(Orders.SHAPE);
        assert a.slowEvent(499,500).isEmpty();
        assert a.slowEvent(500,600).isEmpty();
        assert !a.slowEvent(500,500).isEmpty();
        assert !a.template().contains("345");
        assert !SqlShape.of("SELECT 'can''t disclose' FROM orders").template().contains("disclose");
        assert !SqlShape.of("SELECT $$secret$$").slowEvent(600,500).containsKey("template");
        assert SqlShape.of("SELECT " + "status,".repeat(100) + "id FROM orders").template().length()==256;
        var dir = Files.createTempDirectory("orders-ranking").toString();
        var nodes = Set.of("n1","n2");
        var first = new SqlRanking("n1",nodes,100,60000,dir);
        var second = new SqlRanking("n2",nodes,100,60000,dir);
        var left = new HashMap<String,Long>();
        var right = new HashMap<String,Long>();
        for (int i=0; i<101; i++) (i%2==0?left:right).put("q"+i,(long)i);
        right.put("q0",200L);
        assert first.rank(0,left).isEmpty();
        assert second.rank(0,right).isEmpty();
        var top = first.rank(1,left);
        assert top.equals(second.rank(1,right));
        assert top.size()==100 && top.contains("q0") && !top.contains("q1");
        try (var ignored = Files.list(java.nio.file.Path.of(dir))) {
            assert ignored.count() == 4;
        }
        var registry = new SimpleMeterRegistry();
        try {
            var metrics = new SqlMetrics(registry,"n1",Set.of("n1"),2,1000,"");
            var b = SqlShape.of("SELECT b FROM orders");
            var c = SqlShape.of("SELECT c FROM orders");
            var d = SqlShape.of("SELECT d FROM orders");
            metrics.record(a,1);
            metrics.record(b,2);
            metrics.record(c,3);
            metrics.record(d,4);
            assert registry.get("orders.sql").timers().stream().mapToLong(t -> t.count()).sum()==4;
            metrics.refresh();
            for (var key: List.of(a,b,c,d)) metrics.record(key,1);
            assert registry.get("orders.sql").tag("fingerprint","other").timer().count()==5;
            assert registry.get("orders.sql").timers().size()==3;
            metrics.record(a,50);
            metrics.refresh();
            metrics.record(a,1);
            assert registry.get("orders.sql").tag("fingerprint",a.fingerprint()).timer().count()==1;
            assert registry.get("orders.sql").timers().size()<=3;
        } finally { registry.close(); }
        System.out.println("SQL replay passed");
    }
}
