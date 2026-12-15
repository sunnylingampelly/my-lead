package si.leadorbit.mail.configset;

import java.util.List;

import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import si.leadorbit.mail.tenant.TenantService;

@RestController
@RequestMapping("/v1/tenants/{organizationId}/configuration-sets")
public class ConfigSetController {

    private final ConfigurationSetService service;
    private final TenantService tenants;

    public ConfigSetController(ConfigurationSetService service, TenantService tenants) {
        this.service = service;
        this.tenants = tenants;
    }

    public record CreateRequest(@NotBlank String name, @NotNull ConfigSetSettings.Purpose purpose,
                                ConfigSetSettings settings) {
    }

    @GetMapping
    public List<ConfigSetRecord> list(@PathVariable String organizationId) {
        tenants.require(organizationId);
        return service.list(organizationId);
    }

    @GetMapping("/{name}")
    public ConfigSetRecord get(@PathVariable String organizationId, @PathVariable String name) {
        return service.get(organizationId, name);
    }

    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    public ConfigSetRecord create(@PathVariable String organizationId, @Valid @RequestBody CreateRequest req) {
        return service.create(tenants.require(organizationId), req.name(), req.purpose(), req.settings());
    }

    @PatchMapping("/{name}")
    public ConfigSetRecord update(@PathVariable String organizationId, @PathVariable String name,
                                  @RequestBody ConfigSetSettings patch) {
        return service.update(organizationId, name, patch);
    }

    @DeleteMapping("/{name}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void delete(@PathVariable String organizationId, @PathVariable String name) {
        service.delete(organizationId, name);
    }

    @PostMapping("/{name}/events")
    public ConfigSetRecord enableEvents(@PathVariable String organizationId, @PathVariable String name) {
        return service.enableEvents(organizationId, name);
    }
}
