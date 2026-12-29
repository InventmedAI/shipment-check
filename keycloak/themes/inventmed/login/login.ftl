<#import "template.ftl" as layout>
<@layout.registrationLayout displayMessage=!messagesPerField.existsError('username','password') displayInfo=realm.password && realm.registrationAllowed && !registrationDisabled??; section>
    <#if section = "header">
        InventMed ID
    <#elseif section = "form">
        <div id="kc-form">
          <div id="kc-form-wrapper">
            <#if realm.password>
                <form id="kc-form-login" onsubmit="login.disabled = true; return true;" action="${url.loginAction}" method="post">
                    <div class="form-group">
                        <label for="username">Почта или логин</label>
                        <input tabindex="1" id="username" name="username" value="${(login.username!'')}" type="text" autofocus autocomplete="username"/>
                    </div>
                    <div class="form-group">
                        <label for="password">Пароль</label>
                        <input tabindex="2" id="password" name="password" type="password" autocomplete="current-password"/>
                    </div>
                    <div id="kc-form-buttons">
                        <input tabindex="4" name="login" id="kc-login" type="submit" value="Войти"/>
                    </div>
                </form>
            </#if>
          </div>
        </div>
    </#if>
</@layout.registrationLayout>
