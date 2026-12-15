package si.leadorbit.mail.domain;

import java.util.List;

import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;

import jakarta.validation.constraints.NotBlank;
import si.leadorbit.mail.tenant.TenantService;

@RestController
@RequestMapping("/v1/tenants/{organizationId}/domains")
public class DomainController {

    private final DomainService service;
    private final TenantService tenants;

    public DomainController(DomainService service, TenantService tenants) {
        this.service = service;
        this.tenants = tenants;
    }

    public record DomainView(DomainRecord domain, List<DnsRecord> dnsRecords) {
    }

    public record DefaultSetRequest(@NotBlank String configurationSet) {
    }

    private DomainView view(DomainRecord d) {
        return new DomainView(d, service.dnsRecords(d));
    }

    @GetMapping
    public List<DomainView> list(@PathVariable String organizationId) {
        tenants.require(organizationId);
        return service.list(organizationId).stream().map(this::view).toList();
    }

    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    public DomainView add(@PathVariable String organizationId, @RequestBody DomainService.AddDomain req) {
        return view(service.add(tenants.require(organizationId), req));
    }

    @GetMapping("/{id}")
    public DomainView get(@PathVariable String organizationId, @PathVariable String id) {
        return view(service.get(organizationId, id));
    }

    @PostMapping("/{id}/verify")
    public DomainView verify(@PathVariable String organizationId, @PathVariable String id) {
        return view(service.refresh(organizationId, id));
    }

    @PutMapping("/{id}/configuration-set")
    public DomainView defaultSet(@PathVariable String organizationId, @PathVariable String id,
                                 @RequestBody @jakarta.validation.Valid DefaultSetRequest req) {
        return view(service.setDefaultConfigSet(organizationId, id, req.configurationSet()));
    }

    @DeleteMapping("/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void delete(@PathVariable String organizationId, @PathVariable String id) {
        service.delete(tenants.require(organizationId), id);
    }
}
