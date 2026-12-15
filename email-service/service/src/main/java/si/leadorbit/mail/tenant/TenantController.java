package si.leadorbit.mail.tenant;

import java.util.Map;

import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;

import jakarta.validation.constraints.NotBlank;

@RestController
@RequestMapping("/v1/tenants")
public class TenantController {

    private final TenantService service;

    public TenantController(TenantService service) {
        this.service = service;
    }

    public record CreateRequest(@NotBlank String organizationId, String reputationPolicy, Double maxSendRate) {
    }

    public record PolicyRequest(@NotBlank String reputationPolicy) {
    }

    public record RateRequest(Double maxSendRate) {
    }

    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    public TenantRecord create(@RequestBody @jakarta.validation.Valid CreateRequest req) {
        return service.create(req.organizationId(), req.reputationPolicy(), req.maxSendRate());
    }

    @GetMapping("/{organizationId}")
    public Map<String, Object> status(@PathVariable String organizationId) {
        return service.status(organizationId);
    }

    @PutMapping("/{organizationId}/reputation-policy")
    public TenantRecord policy(@PathVariable String organizationId,
                               @RequestBody @jakarta.validation.Valid PolicyRequest req) {
        return service.setReputationPolicy(organizationId, req.reputationPolicy());
    }

    @PutMapping("/{organizationId}/rate")
    public TenantRecord rate(@PathVariable String organizationId, @RequestBody RateRequest req) {
        return service.setRate(organizationId, req.maxSendRate());
    }

    @PostMapping("/{organizationId}/pause")
    public TenantRecord pause(@PathVariable String organizationId) {
        return service.setSending(organizationId, false);
    }

    @PostMapping("/{organizationId}/resume")
    public TenantRecord resume(@PathVariable String organizationId) {
        return service.setSending(organizationId, true);
    }
}
