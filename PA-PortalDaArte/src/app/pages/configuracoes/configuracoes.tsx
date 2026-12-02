import React, { useEffect, useState } from 'react';
import { router } from 'expo-router';
import {
  ActivityIndicator,
  FlatList,
  Modal,
  Platform,
  SafeAreaView,
  ScrollView,
  StatusBar,
  StyleSheet,
  Switch,
  TextInput,
  TouchableOpacity,
  useWindowDimensions,
  View,
} from 'react-native';
import { Accessibility, AlignLeft, ChevronDown, Eye, EyeOff, KeyRound, LockKeyhole, Mail, MapPin, Pencil, Phone, RotateCcw, Save, ShieldCheck, Sparkles, Type, UserRound, X } from 'lucide-react-native';
import Header from '../../../components/Header';
import Sidebar from '../../../components/Sidebar';
import { DESKTOP_BREAKPOINT, MOBILE_BREAKPOINT } from '../../../constants/responsive';
import { VLibrasText as Text } from '../../../components/accessibility/VLibrasText';
import {
  FONT_SCALE_OPTIONS,
  useAccessibility,
  type FontScale,
} from '../../../components/accessibility/AccessibilityContext';
import { useAuth } from '../../../components/context/AuthContext';
import { apiFetch } from '../../services/api';
import { useTheme } from '../../../components/context/ThemeContext';

const FONT_LABELS: Record<FontScale, string> = {
  1: '100%',
  1.25: '125%',
  1.5: '150%',
  1.75: '175%',
  2: '200%',
};

type AccountNotice = { type: 'success' | 'error'; message: string } | null;
type DocumentType = 'cpf' | 'cnpj';
type AccountForm = {
  fullName: string;
  email: string;
  phone: string;
  city: string;
  state: string;
};
type LocationPicker = 'state' | 'city' | null;

const onlyDigits = (value: string) => value.replace(/\D/g, '');

const formatDocument = (value: string, type: DocumentType) => {
  const digits = onlyDigits(value).slice(0, type === 'cpf' ? 11 : 14);
  if (type === 'cpf') {
    return digits
      .replace(/(\d{3})(\d)/, '$1.$2')
      .replace(/(\d{3})(\d)/, '$1.$2')
      .replace(/(\d{3})(\d{1,2})$/, '$1-$2');
  }
  return digits
    .replace(/(\d{2})(\d)/, '$1.$2')
    .replace(/(\d{3})(\d)/, '$1.$2')
    .replace(/(\d{3})(\d)/, '$1/$2')
    .replace(/(\d{4})(\d{1,2})$/, '$1-$2');
};

const utf8ByteLength = (value: string) => Array.from(value).reduce((total, character) => {
  const code = character.codePointAt(0) || 0;
  return total + (code <= 0x7f ? 1 : code <= 0x7ff ? 2 : code <= 0xffff ? 3 : 4);
}, 0);

const readApiResponse = async (response: Response) => {
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = payload?.detail;
    const message = Array.isArray(detail)
      ? detail.map((item: any) => item?.msg || item?.message).filter(Boolean).join(' ')
      : typeof detail === 'string' ? detail : null;
    throw new Error(message || 'Não foi possível concluir a solicitação. Tente novamente.');
  }
  return payload;
};

export default function ConfiguracoesScreen() {
  const { width } = useWindowDimensions();
  const { status, signOut } = useAuth();
  const { theme, isLightMode } = useTheme();
  const {
    fontScale,
    highContrast,
    readingSpacing,
    screenReaderEnabled,
    setFontScale,
    setHighContrast,
    setReadingSpacing,
    resetAccessibility,
  } = useAccessibility();

  const showSidebar = status === 'authenticated' && width >= DESKTOP_BREAKPOINT;
  const compact = width < MOBILE_BREAKPOINT;
  const styles = getStyles(theme, compact);
  const [activeTab, setActiveTab] = useState<'account' | 'accessibility'>('account');
  const [account, setAccount] = useState<AccountForm>({ fullName: '', email: '', phone: '', city: '', state: '' });
  const [savedAccount, setSavedAccount] = useState<AccountForm>({ fullName: '', email: '', phone: '', city: '', state: '' });
  const [documentType, setDocumentType] = useState<DocumentType>('cpf');
  const [savedDocumentType, setSavedDocumentType] = useState<DocumentType>('cpf');
  const [documentValue, setDocumentValue] = useState('');
  const [savedDocumentValue, setSavedDocumentValue] = useState('');
  const [isEditingPersonal, setIsEditingPersonal] = useState(false);
  const [isEditingEmail, setIsEditingEmail] = useState(false);
  const [isEditingPassword, setIsEditingPassword] = useState(false);
  const [loadingAccount, setLoadingAccount] = useState(true);
  const [savingPersonal, setSavingPersonal] = useState(false);
  const [savingEmail, setSavingEmail] = useState(false);
  const [savingPassword, setSavingPassword] = useState(false);
  const [notice, setNotice] = useState<AccountNotice>(null);
  const [newEmail, setNewEmail] = useState('');
  const [emailCurrentPassword, setEmailCurrentPassword] = useState('');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showEmailPassword, setShowEmailPassword] = useState(false);
  const [showCurrentPassword, setShowCurrentPassword] = useState(false);
  const [showNewPassword, setShowNewPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [ibgeStates, setIbgeStates] = useState<string[]>([]);
  const [ibgeCities, setIbgeCities] = useState<string[]>([]);
  const [loadingStates, setLoadingStates] = useState(false);
  const [loadingCities, setLoadingCities] = useState(false);
  const [activeLocationPicker, setActiveLocationPicker] = useState<LocationPicker>(null);
  const [statesError, setStatesError] = useState('');
  const [citiesError, setCitiesError] = useState('');

  // Mantém o mesmo fluxo do cadastro: estados e municípios são consultados
  // diretamente no serviço oficial de localidades do IBGE.
  useEffect(() => {
    let active = true;
    const fetchIbgeStates = async () => {
      setLoadingStates(true);
      try {
        const response = await fetch('https://servicodados.ibge.gov.br/api/v1/localidades/estados');
        if (!response.ok) throw new Error('Não foi possível carregar os estados.');
        const data = await response.json();
        const states = (Array.isArray(data) ? data : [])
          .map((item: any) => item?.sigla)
          .filter((uf: unknown): uf is string => typeof uf === 'string' && uf.length === 2)
          .sort((a: string, b: string) => a.localeCompare(b, 'pt-BR'));
        if (active) setIbgeStates(states);
        if (active) setStatesError('');
      } catch (error) {
        console.error('Erro ao buscar estados no IBGE:', error);
        if (active) {
          setIbgeStates([]);
          setStatesError('Não foi possível carregar os estados. Verifique sua conexão e tente novamente.');
        }
      } finally {
        if (active) setLoadingStates(false);
      }
    };
    void fetchIbgeStates();
    return () => { active = false; };
  }, []);

  // Ao selecionar/carregar uma UF, busca somente os municípios daquele estado.
  useEffect(() => {
    let active = true;
    const uf = account.state.trim().toUpperCase();
    if (!uf) {
      setIbgeCities([]);
      setLoadingCities(false);
      return () => { active = false; };
    }

    const fetchIbgeCities = async () => {
      setLoadingCities(true);
      setCitiesError('');
      try {
        const response = await fetch(`https://servicodados.ibge.gov.br/api/v1/localidades/estados/${encodeURIComponent(uf)}/municipios`);
        if (!response.ok) throw new Error('Não foi possível carregar as cidades.');
        const data = await response.json();
        const cities = (Array.isArray(data) ? data : [])
          .map((item: any) => item?.nome)
          .filter((name: unknown): name is string => typeof name === 'string' && name.length > 0)
          .sort((a: string, b: string) => a.localeCompare(b, 'pt-BR'));
        if (active) setIbgeCities(cities);
      } catch (error) {
        console.error(`Erro ao buscar municípios de ${uf} no IBGE:`, error);
        if (active) {
          setIbgeCities([]);
          setCitiesError('Não foi possível carregar as cidades. Verifique sua conexão e tente novamente.');
        }
      } finally {
        if (active) setLoadingCities(false);
      }
    };

    void fetchIbgeCities();
    return () => { active = false; };
  }, [account.state]);

  useEffect(() => {
    let active = true;
    if (status === 'loading') {
      setLoadingAccount(true);
      return () => { active = false; };
    }
    if (status !== 'authenticated') {
      setLoadingAccount(false);
      return () => { active = false; };
    }

    const loadAccount = async () => {
      setLoadingAccount(true);
      try {
        const response = await apiFetch('/api/perfis/me');
        const payload = await readApiResponse(response);
        const data = payload?.dados || {};
        if (!active) return;
        const loadedAccount: AccountForm = {
          fullName: data.nome_completo || '',
          email: data.email || '',
          phone: data.telefone || '',
          city: data.cidade || '',
          state: data.estado || '',
        };
        setAccount(loadedAccount);
        setSavedAccount(loadedAccount);
        const selectedType: DocumentType = data.tipo_documento === 'cnpj' ? 'cnpj' : 'cpf';
        const loadedDocument = formatDocument(selectedType === 'cpf' ? data.cpf || '' : data.cnpj || '', selectedType);
        setDocumentType(selectedType);
        setSavedDocumentType(selectedType);
        setDocumentValue(loadedDocument);
        setSavedDocumentValue(loadedDocument);
        setIsEditingPersonal(false);
        setIsEditingEmail(false);
        setIsEditingPassword(false);
        setNewEmail('');
        setEmailCurrentPassword('');
        setCurrentPassword('');
        setNewPassword('');
        setConfirmPassword('');
        setNotice(null);
      } catch (error: any) {
        if (active) setNotice({ type: 'error', message: error?.message || 'Não foi possível carregar os dados da conta.' });
      } finally {
        if (active) setLoadingAccount(false);
      }
    };

    void loadAccount();
    return () => { active = false; };
  }, [status]);

  const handleSavePersonal = async () => {
    const documentDigits = onlyDigits(documentValue);
    if (!account.fullName.trim()) {
      setNotice({ type: 'error', message: 'Informe seu nome completo.' });
      return;
    }
    if (documentDigits && documentDigits.length !== (documentType === 'cpf' ? 11 : 14)) {
      setNotice({ type: 'error', message: documentType === 'cpf' ? 'O CPF deve conter 11 dígitos.' : 'O CNPJ deve conter 14 dígitos.' });
      return;
    }
    if (!documentDigits) {
      setNotice({ type: 'error', message: 'Informe o CPF ou CNPJ da conta.' });
      return;
    }
    setSavingPersonal(true);
    setNotice(null);
    try {
      const response = await apiFetch('/api/perfis/me', {
        method: 'PUT',
        body: JSON.stringify({
          nome_completo: account.fullName.trim(),
          telefone: account.phone.trim() || null,
          cidade: account.city.trim() || null,
          estado: account.state.trim().toUpperCase() || null,
          cpf: documentType === 'cpf' ? documentDigits : null,
          cnpj: documentType === 'cnpj' ? documentDigits : null,
        }),
      });
      await readApiResponse(response);
      setSavedAccount(account);
      setSavedDocumentType(documentType);
      setSavedDocumentValue(documentValue);
      setIsEditingPersonal(false);
      setNotice({ type: 'success', message: 'Seus dados pessoais foram atualizados.' });
    } catch (error: any) {
      setNotice({ type: 'error', message: error?.message || 'Não foi possível salvar seus dados.' });
    } finally {
      setSavingPersonal(false);
    }
  };

  const handleSaveEmail = async () => {
    const normalizedEmail = newEmail.trim().toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(normalizedEmail)) {
      setNotice({ type: 'error', message: 'Informe um novo e-mail válido.' });
      return;
    }
    if (!emailCurrentPassword) {
      setNotice({ type: 'error', message: 'Informe sua senha atual para confirmar a alteração do e-mail.' });
      return;
    }
    setSavingEmail(true);
    setNotice(null);
    try {
      const response = await apiFetch('/api/conta/email', {
        method: 'PUT',
        body: JSON.stringify({ novo_email: normalizedEmail, senha_atual: emailCurrentPassword }),
      });
      const payload = await readApiResponse(response);
      const updatedEmail = payload.email || normalizedEmail;
      setAccount((current) => ({ ...current, email: updatedEmail }));
      setSavedAccount((current) => ({ ...current, email: updatedEmail }));
      setNewEmail('');
      setEmailCurrentPassword('');
      setIsEditingEmail(false);
      setNotice({ type: 'success', message: 'Seu e-mail de acesso foi atualizado.' });
    } catch (error: any) {
      setNotice({ type: 'error', message: error?.message || 'Não foi possível atualizar o e-mail.' });
    } finally {
      setSavingEmail(false);
    }
  };

  const handleSavePassword = async () => {
    if (!currentPassword || !newPassword || !confirmPassword) {
      setNotice({ type: 'error', message: 'Preencha todos os campos de senha.' });
      return;
    }
    if (newPassword.length < 8 || utf8ByteLength(newPassword) > 72 || !newPassword.trim()) {
      setNotice({ type: 'error', message: 'A nova senha deve ter ao menos 8 caracteres e até 72 bytes em UTF-8.' });
      return;
    }
    if (newPassword !== confirmPassword) {
      setNotice({ type: 'error', message: 'A confirmação não corresponde à nova senha.' });
      return;
    }
    setSavingPassword(true);
    setNotice(null);
    try {
      const response = await apiFetch('/api/conta/senha', {
        method: 'PUT',
        body: JSON.stringify({ senha_atual: currentPassword, nova_senha: newPassword }),
      });
      await readApiResponse(response);
      setNotice({ type: 'success', message: 'Senha alterada. Você será desconectado para proteger sua conta.' });
      await new Promise((resolve) => setTimeout(resolve, 900));
      await signOut();
      router.replace('/pages/login/login' as any);
    } catch (error: any) {
      setNotice({ type: 'error', message: error?.message || 'Não foi possível atualizar a senha.' });
      setSavingPassword(false);
    }
  };

  const cancelPersonalEdit = () => {
    setAccount(savedAccount);
    setDocumentType(savedDocumentType);
    setDocumentValue(savedDocumentValue);
    setIsEditingPersonal(false);
    setNotice(null);
  };

  const cancelEmailEdit = () => {
    setNewEmail('');
    setEmailCurrentPassword('');
    setIsEditingEmail(false);
    setNotice(null);
  };

  const cancelPasswordEdit = () => {
    setCurrentPassword('');
    setNewPassword('');
    setConfirmPassword('');
    setIsEditingPassword(false);
    setNotice(null);
  };

  const openLocationPicker = (picker: Exclude<LocationPicker, null>) => {
    if (picker === 'city' && !account.state.trim()) {
      setNotice({ type: 'error', message: 'Selecione o estado antes de escolher a cidade.' });
      return;
    }
    setActiveLocationPicker(picker);
  };

  const selectLocationOption = (value: string) => {
    if (activeLocationPicker === 'state') {
      setAccount((current) => ({ ...current, state: value, city: '' }));
    } else if (activeLocationPicker === 'city') {
      setAccount((current) => ({ ...current, city: value }));
    }
    setActiveLocationPicker(null);
    setStatesError('');
    setCitiesError('');
    setNotice(null);
  };

  return (
    <SafeAreaView style={styles.container}>
      <StatusBar
        barStyle={highContrast || isLightMode ? 'dark-content' : 'light-content'}
        backgroundColor={theme.headerBg}
      />

      <View style={styles.dashboardContainer}>
        {showSidebar ? <Sidebar /> : null}

        <View style={styles.mainContent}>
          <Header />

          <ScrollView
            style={styles.scrollView}
            contentContainerStyle={styles.scrollContent}
            showsVerticalScrollIndicator={false}
          >
            <View style={styles.contentWrapper}>
              <View style={styles.settingsHero}>
                <View style={styles.settingsHeroOrb} accessible={false} />
                <View style={styles.settingsHeroEyebrowRow}>
                  <Sparkles size={15} color={theme.artGold || theme.accent} accessible={false} />
                  <Text style={styles.settingsHeroEyebrow}>SEU PORTAL, DO SEU JEITO</Text>
                </View>
                <Text style={styles.settingsHeroTitle} accessibilityRole="header">Sua conta e sua experiência, do seu jeito.</Text>
                <Text style={styles.settingsHeroText}>
                  Gerencie seus dados de acesso, informações pessoais e recursos de acessibilidade sem perder a identidade visual do Portal da Arte.
                </Text>
              </View>

              <View style={styles.tabs} accessibilityRole="tablist">
                <TouchableOpacity
                  style={[styles.tabButton, activeTab === 'account' && styles.tabButtonActive]}
                  onPress={() => { setActiveTab('account'); setNotice(null); }}
                  activeOpacity={0.8}
                  accessibilityRole="tab"
                  accessibilityState={{ selected: activeTab === 'account' }}
                >
                  <UserRound size={17} color={activeTab === 'account' ? theme.accent : theme.textSecondary} accessible={false} />
                  <Text style={[styles.tabButtonText, activeTab === 'account' && styles.tabButtonTextActive]}>Minha conta</Text>
                </TouchableOpacity>
                <TouchableOpacity
                  style={[styles.tabButton, activeTab === 'accessibility' && styles.tabButtonActive]}
                  onPress={() => { setActiveTab('accessibility'); setNotice(null); }}
                  activeOpacity={0.8}
                  accessibilityRole="tab"
                  accessibilityState={{ selected: activeTab === 'accessibility' }}
                >
                  <Eye size={17} color={activeTab === 'accessibility' ? theme.accent : theme.textSecondary} accessible={false} />
                  <Text style={[styles.tabButtonText, activeTab === 'accessibility' && styles.tabButtonTextActive]}>Acessibilidade</Text>
                </TouchableOpacity>
              </View>

              {activeTab === 'account' ? (
                <View>
                  {notice ? (
                    <View style={[styles.notice, notice.type === 'error' ? styles.noticeError : styles.noticeSuccess]} accessibilityRole="alert">
                      <Text style={styles.noticeText}>{notice.message}</Text>
                    </View>
                  ) : null}

                  {status === 'loading' || loadingAccount ? (
                    <View style={styles.loadingCard}>
                      <ActivityIndicator size="large" color={theme.accent} />
                      <Text style={styles.helperText}>Carregando os dados da sua conta...</Text>
                    </View>
                  ) : status !== 'authenticated' ? (
                    <View style={styles.card}>
                      <View style={styles.sectionHeader}>
                        <View style={styles.sectionIcon}><ShieldCheck size={20} color={theme.accent} accessible={false} /></View>
                        <View style={styles.sectionCopy}>
                          <Text style={styles.sectionTitle} accessibilityRole="header">Entre na sua conta</Text>
                          <Text style={styles.sectionDescription}>Faça login para consultar e atualizar seus dados pessoais, e-mail e senha.</Text>
                        </View>
                      </View>
                      <TouchableOpacity style={styles.primaryButton} onPress={() => router.push('/pages/login/login' as any)} activeOpacity={0.82}>
                        <Text style={styles.primaryButtonText}>Entrar na conta</Text>
                      </TouchableOpacity>
                    </View>
                  ) : (
                    <>
                      <View style={styles.card}>
                        <View style={styles.accountSectionHeading}>
                          <View style={[styles.sectionHeader, styles.sectionHeaderNoMargin]}>
                            <View style={styles.sectionIcon}><UserRound size={20} color={theme.accent} accessible={false} /></View>
                            <View style={styles.sectionCopy}>
                              <Text style={styles.sectionTitle} accessibilityRole="header">Dados pessoais</Text>
                              <Text style={styles.sectionDescription}>Informações cadastradas na sua conta do Portal da Arte.</Text>
                            </View>
                          </View>
                          {!isEditingPersonal ? (
                            <TouchableOpacity
                              style={styles.editActionButton}
                              onPress={() => { setIsEditingPersonal(true); setNotice(null); }}
                              activeOpacity={0.8}
                              accessibilityRole="button"
                              accessibilityLabel="Editar dados pessoais"
                            >
                              <Pencil size={15} color={theme.accent} accessible={false} />
                              <Text style={styles.editActionText}>Editar</Text>
                            </TouchableOpacity>
                          ) : null}
                        </View>

                        {isEditingPersonal ? (
                          <>
                            <View style={styles.formField}>
                              <Text style={styles.fieldLabel}>Nome completo</Text>
                              <TextInput value={account.fullName} onChangeText={(value) => setAccount((current) => ({ ...current, fullName: value }))} style={styles.fieldInput} placeholder="Seu nome completo" placeholderTextColor={theme.textSecondary} autoCapitalize="words" returnKeyType="next" />
                            </View>

                            <View style={styles.formField}>
                              <Text style={styles.fieldLabel}>Documento</Text>
                              <View style={styles.documentTypeRow}>
                                <TouchableOpacity style={[styles.documentTypeButton, documentType === 'cpf' && styles.documentTypeButtonActive]} onPress={() => { setDocumentType('cpf'); setDocumentValue(''); }} accessibilityRole="radio" accessibilityState={{ checked: documentType === 'cpf' }}>
                                  <Text style={[styles.documentTypeText, documentType === 'cpf' && styles.documentTypeTextActive]}>CPF</Text>
                                </TouchableOpacity>
                                <TouchableOpacity style={[styles.documentTypeButton, documentType === 'cnpj' && styles.documentTypeButtonActive]} onPress={() => { setDocumentType('cnpj'); setDocumentValue(''); }} accessibilityRole="radio" accessibilityState={{ checked: documentType === 'cnpj' }}>
                                  <Text style={[styles.documentTypeText, documentType === 'cnpj' && styles.documentTypeTextActive]}>CNPJ</Text>
                                </TouchableOpacity>
                              </View>
                              <TextInput value={documentValue} onChangeText={(value) => setDocumentValue(formatDocument(value, documentType))} style={styles.fieldInput} placeholder={documentType === 'cpf' ? '000.000.000-00' : '00.000.000/0000-00'} placeholderTextColor={theme.textSecondary} keyboardType="numeric" maxLength={documentType === 'cpf' ? 14 : 18} />
                            </View>

                            <View style={styles.fieldGrid}>
                              <View style={[styles.formField, styles.fieldColumn]}>
                                <Text style={styles.fieldLabel}>Telefone</Text>
                                <View style={styles.inputWithIcon}>
                                  <Phone size={16} color={theme.textSecondary} accessible={false} />
                                  <TextInput value={account.phone} onChangeText={(value) => setAccount((current) => ({ ...current, phone: value }))} style={styles.fieldInputInline} placeholder="(00) 00000-0000" placeholderTextColor={theme.textSecondary} keyboardType="phone-pad" />
                                </View>
                              </View>
                              <View style={[styles.formField, styles.fieldColumn]}>
                                <Text style={styles.fieldLabel}>Cidade</Text>
                                <TouchableOpacity
                                  style={[styles.locationSelect, !account.state && styles.locationSelectDisabled]}
                                  onPress={() => openLocationPicker('city')}
                                  disabled={!account.state || loadingCities}
                                  activeOpacity={0.8}
                                  accessibilityRole="button"
                                  accessibilityLabel={`Selecionar cidade${account.city ? `: ${account.city}` : ''}`}
                                >
                                  <MapPin size={16} color={theme.textSecondary} accessible={false} />
                                  <Text numberOfLines={1} style={[styles.locationSelectText, !account.city && styles.locationSelectPlaceholder]}>
                                    {account.city || (account.state ? 'Selecione a cidade' : 'Selecione o estado primeiro')}
                                  </Text>
                                  {loadingCities ? <ActivityIndicator size="small" color={theme.accent} /> : <ChevronDown size={16} color={theme.textSecondary} accessible={false} />}
                                </TouchableOpacity>
                              </View>
                            </View>
                            <View style={[styles.formField, styles.stateField]}>
                              <Text style={styles.fieldLabel}>Estado (UF)</Text>
                              <TouchableOpacity
                                style={styles.locationSelect}
                                onPress={() => openLocationPicker('state')}
                                activeOpacity={0.8}
                                accessibilityRole="button"
                                accessibilityLabel={`Selecionar estado${account.state ? `: ${account.state}` : ''}`}
                              >
                                <MapPin size={16} color={theme.textSecondary} accessible={false} />
                                <Text style={[styles.locationSelectText, !account.state && styles.locationSelectPlaceholder]}>
                                  {account.state || 'Selecione o estado'}
                                </Text>
                                {loadingStates ? <ActivityIndicator size="small" color={theme.accent} /> : <ChevronDown size={16} color={theme.textSecondary} accessible={false} />}
                              </TouchableOpacity>
                            </View>

                            <View style={styles.editActionsRow}>
                              <TouchableOpacity style={[styles.primaryButton, savingPersonal && styles.buttonDisabled]} onPress={handleSavePersonal} disabled={savingPersonal} activeOpacity={0.82}>
                                {savingPersonal ? <ActivityIndicator size="small" color="#FFFFFF" /> : <Save size={17} color="#FFFFFF" accessible={false} />}
                                <Text style={styles.primaryButtonText}>{savingPersonal ? 'Salvando...' : 'Salvar alterações'}</Text>
                              </TouchableOpacity>
                              <TouchableOpacity style={styles.cancelActionButton} onPress={cancelPersonalEdit} disabled={savingPersonal} activeOpacity={0.8}>
                                <X size={16} color={theme.textSecondary} accessible={false} />
                                <Text style={styles.cancelActionText}>Cancelar</Text>
                              </TouchableOpacity>
                            </View>
                          </>
                        ) : (
                          <View style={styles.detailsGrid}>
                            <View style={styles.detailItem}>
                              <Text style={styles.detailLabel}>Nome completo</Text>
                              <Text style={styles.detailValue}>{account.fullName || 'Não informado'}</Text>
                            </View>
                            <View style={styles.detailItem}>
                              <Text style={styles.detailLabel}>{documentType.toUpperCase()}</Text>
                              <Text style={styles.detailValue}>{documentValue || 'Não informado'}</Text>
                            </View>
                            <View style={styles.detailItem}>
                              <Text style={styles.detailLabel}>Telefone</Text>
                              <Text style={styles.detailValue}>{account.phone || 'Não informado'}</Text>
                            </View>
                            <View style={styles.detailItem}>
                              <Text style={styles.detailLabel}>Cidade</Text>
                              <Text style={styles.detailValue}>{account.city || 'Não informado'}</Text>
                            </View>
                            <View style={styles.detailItem}>
                              <Text style={styles.detailLabel}>Estado</Text>
                              <Text style={styles.detailValue}>{account.state || 'Não informado'}</Text>
                            </View>
                          </View>
                        )}
                      </View>

                      <View style={styles.card}>
                        <View style={styles.accountSectionHeading}>
                          <View style={[styles.sectionHeader, styles.sectionHeaderNoMargin]}>
                            <View style={styles.sectionIcon}><Mail size={20} color={theme.accent} accessible={false} /></View>
                            <View style={styles.sectionCopy}>
                              <Text style={styles.sectionTitle} accessibilityRole="header">E-mail de acesso</Text>
                              <Text style={styles.sectionDescription}>Endereço usado para entrar na plataforma.</Text>
                            </View>
                          </View>
                          {!isEditingEmail ? (
                            <TouchableOpacity style={styles.editActionButton} onPress={() => { setNewEmail(''); setEmailCurrentPassword(''); setIsEditingEmail(true); setNotice(null); }} activeOpacity={0.8} accessibilityRole="button" accessibilityLabel="Editar e-mail de acesso">
                              <Pencil size={15} color={theme.accent} accessible={false} />
                              <Text style={styles.editActionText}>Editar</Text>
                            </TouchableOpacity>
                          ) : null}
                        </View>
                        <View style={styles.currentEmailBox}>
                          <Text style={styles.fieldLabel}>E-mail cadastrado</Text>
                          <Text style={styles.currentEmailText}>{account.email || 'Não informado'}</Text>
                        </View>
                        {isEditingEmail ? (
                          <>
                            <View style={styles.formField}>
                              <Text style={styles.fieldLabel}>Novo e-mail</Text>
                              <TextInput value={newEmail} onChangeText={setNewEmail} style={styles.fieldInput} placeholder="voce@exemplo.com" placeholderTextColor={theme.textSecondary} keyboardType="email-address" autoCapitalize="none" autoCorrect={false} />
                            </View>
                            <View style={styles.formField}>
                              <Text style={styles.fieldLabel}>Confirme com sua senha atual</Text>
                              <View style={styles.passwordInputRow}>
                                <TextInput value={emailCurrentPassword} onChangeText={setEmailCurrentPassword} style={styles.passwordFieldInput} placeholder="Senha atual" placeholderTextColor={theme.textSecondary} secureTextEntry={!showEmailPassword} autoCapitalize="none" />
                                <TouchableOpacity onPress={() => setShowEmailPassword((value) => !value)} style={styles.passwordVisibilityButton} accessibilityLabel={showEmailPassword ? 'Ocultar senha' : 'Mostrar senha'}>
                                  {showEmailPassword ? <EyeOff size={18} color={theme.textSecondary} /> : <Eye size={18} color={theme.textSecondary} />}
                                </TouchableOpacity>
                              </View>
                            </View>
                            <View style={styles.editActionsRow}>
                              <TouchableOpacity style={[styles.primaryButton, savingEmail && styles.buttonDisabled]} onPress={handleSaveEmail} disabled={savingEmail} activeOpacity={0.82}>
                                {savingEmail ? <ActivityIndicator size="small" color="#FFFFFF" /> : <Mail size={17} color="#FFFFFF" accessible={false} />}
                                <Text style={styles.primaryButtonText}>{savingEmail ? 'Atualizando...' : 'Salvar e-mail'}</Text>
                              </TouchableOpacity>
                              <TouchableOpacity style={styles.cancelActionButton} onPress={cancelEmailEdit} disabled={savingEmail} activeOpacity={0.8}>
                                <X size={16} color={theme.textSecondary} accessible={false} />
                                <Text style={styles.cancelActionText}>Cancelar</Text>
                              </TouchableOpacity>
                            </View>
                          </>
                        ) : null}
                      </View>

                      <View style={styles.card}>
                        <View style={styles.accountSectionHeading}>
                          <View style={[styles.sectionHeader, styles.sectionHeaderNoMargin]}>
                            <View style={styles.sectionIcon}><LockKeyhole size={20} color={theme.accent} accessible={false} /></View>
                            <View style={styles.sectionCopy}>
                              <Text style={styles.sectionTitle} accessibilityRole="header">Segurança e senha</Text>
                              <Text style={styles.sectionDescription}>Proteja seu acesso ao Portal da Arte.</Text>
                            </View>
                          </View>
                          {!isEditingPassword ? (
                            <TouchableOpacity style={styles.editActionButton} onPress={() => { setCurrentPassword(''); setNewPassword(''); setConfirmPassword(''); setIsEditingPassword(true); setNotice(null); }} activeOpacity={0.8} accessibilityRole="button" accessibilityLabel="Editar senha">
                              <Pencil size={15} color={theme.accent} accessible={false} />
                              <Text style={styles.editActionText}>Editar</Text>
                            </TouchableOpacity>
                          ) : null}
                        </View>
                        {!isEditingPassword ? (
                          <View style={styles.currentEmailBox}>
                            <Text style={styles.fieldLabel}>Senha</Text>
                            <Text style={styles.currentEmailText}>••••••••••••</Text>
                          </View>
                        ) : (
                          <>
                            <View style={styles.formField}>
                              <Text style={styles.fieldLabel}>Senha atual</Text>
                              <View style={styles.passwordInputRow}>
                                <TextInput value={currentPassword} onChangeText={setCurrentPassword} style={styles.passwordFieldInput} placeholder="Sua senha atual" placeholderTextColor={theme.textSecondary} secureTextEntry={!showCurrentPassword} autoCapitalize="none" />
                                <TouchableOpacity onPress={() => setShowCurrentPassword((value) => !value)} style={styles.passwordVisibilityButton} accessibilityLabel={showCurrentPassword ? 'Ocultar senha' : 'Mostrar senha'}>
                                  {showCurrentPassword ? <EyeOff size={18} color={theme.textSecondary} /> : <Eye size={18} color={theme.textSecondary} />}
                                </TouchableOpacity>
                              </View>
                            </View>
                            <View style={styles.formField}>
                              <Text style={styles.fieldLabel}>Nova senha</Text>
                              <View style={styles.passwordInputRow}>
                                <TextInput value={newPassword} onChangeText={setNewPassword} style={styles.passwordFieldInput} placeholder="Mínimo de 8 caracteres" placeholderTextColor={theme.textSecondary} secureTextEntry={!showNewPassword} autoCapitalize="none" />
                                <TouchableOpacity onPress={() => setShowNewPassword((value) => !value)} style={styles.passwordVisibilityButton} accessibilityLabel={showNewPassword ? 'Ocultar senha' : 'Mostrar senha'}>
                                  {showNewPassword ? <EyeOff size={18} color={theme.textSecondary} /> : <Eye size={18} color={theme.textSecondary} />}
                                </TouchableOpacity>
                              </View>
                            </View>
                            <View style={styles.formField}>
                              <Text style={styles.fieldLabel}>Confirmar nova senha</Text>
                              <View style={styles.passwordInputRow}>
                                <TextInput value={confirmPassword} onChangeText={setConfirmPassword} style={styles.passwordFieldInput} placeholder="Digite a nova senha novamente" placeholderTextColor={theme.textSecondary} secureTextEntry={!showConfirmPassword} autoCapitalize="none" />
                                <TouchableOpacity onPress={() => setShowConfirmPassword((value) => !value)} style={styles.passwordVisibilityButton} accessibilityLabel={showConfirmPassword ? 'Ocultar senha' : 'Mostrar senha'}>
                                  {showConfirmPassword ? <EyeOff size={18} color={theme.textSecondary} /> : <Eye size={18} color={theme.textSecondary} />}
                                </TouchableOpacity>
                              </View>
                            </View>
                            <View style={styles.securityHint}>
                              <ShieldCheck size={16} color={theme.accent} accessible={false} />
                              <Text style={styles.securityHintText}>A senha é validada no servidor, armazenada com hash seguro e a alteração encerra as sessões antigas.</Text>
                            </View>
                            <View style={styles.editActionsRow}>
                              <TouchableOpacity style={[styles.primaryButton, savingPassword && styles.buttonDisabled]} onPress={handleSavePassword} disabled={savingPassword} activeOpacity={0.82}>
                                {savingPassword ? <ActivityIndicator size="small" color="#FFFFFF" /> : <KeyRound size={17} color="#FFFFFF" accessible={false} />}
                                <Text style={styles.primaryButtonText}>{savingPassword ? 'Atualizando...' : 'Salvar nova senha'}</Text>
                              </TouchableOpacity>
                              <TouchableOpacity style={styles.cancelActionButton} onPress={cancelPasswordEdit} disabled={savingPassword} activeOpacity={0.8}>
                                <X size={16} color={theme.textSecondary} accessible={false} />
                                <Text style={styles.cancelActionText}>Cancelar</Text>
                              </TouchableOpacity>
                            </View>
                          </>
                        )}
                      </View>

                    </>
                  )}
                </View>
              ) : null}

              {activeTab === 'accessibility' ? (
                <>
                  <View style={styles.card}>
                <View style={styles.sectionHeader}>
                  <View style={styles.sectionIcon} accessible={false}>
                    <Type size={20} color={theme.accent} accessible={false} />
                  </View>
                  <View style={styles.sectionCopy}>
                    <Text style={styles.sectionTitle} accessibilityRole="header">Tamanho da fonte</Text>
                    <Text style={styles.sectionDescription}>
                      Aumente o texto para facilitar a leitura. A alteração é aplicada ao sistema inteiro.
                    </Text>
                  </View>
                </View>

                <View style={styles.fontOptions} accessibilityRole="radiogroup">
                  {FONT_SCALE_OPTIONS.map((scale) => {
                    const selected = fontScale === scale;
                    return (
                      <TouchableOpacity
                        key={scale}
                        style={[styles.fontOption, selected && styles.fontOptionSelected]}
                        onPress={() => setFontScale(scale)}
                        activeOpacity={0.8}
                        accessibilityRole="radio"
                        accessibilityState={{ checked: selected }}
                        accessibilityLabel={`Tamanho da fonte ${FONT_LABELS[scale]}`}
                        accessibilityHint="Toque duas vezes para aplicar este tamanho de fonte"
                      >
                        <Text style={[styles.fontOptionText, selected && styles.fontOptionTextSelected]}>
                          {FONT_LABELS[scale]}
                        </Text>
                      </TouchableOpacity>
                    );
                  })}
                </View>

                <Text style={styles.helperText}>
                  100% é o tamanho original. O ajuste pode chegar a 200% para apoiar pessoas com baixa visão.
                </Text>
              </View>

              <View style={styles.card}>
                <View style={styles.settingRow}>
                  <View style={styles.sectionHeaderInline}>
                    <View style={styles.sectionIcon} accessible={false}>
                      <Eye size={20} color={theme.accent} accessible={false} />
                    </View>
                    <View style={styles.sectionCopy}>
                      <Text style={styles.sectionTitle} accessibilityRole="header">Alto contraste</Text>
                      <Text style={styles.sectionDescription}>
                        Usa fundo branco, textos escuros, bordas fortes e cores de ação com contraste elevado.
                      </Text>
                    </View>
                  </View>

                  <Switch
                    value={highContrast}
                    onValueChange={setHighContrast}
                    trackColor={{ false: theme.borderColor, true: theme.accent }}
                    thumbColor={highContrast ? '#FFFFFF' : '#F4F4F4'}
                    ios_backgroundColor={theme.borderColor}
                    accessibilityRole="switch"
                    accessibilityLabel="Alto contraste"
                    accessibilityHint="Ativa uma paleta com contraste visual reforçado"
                    accessibilityState={{ checked: highContrast }}
                  />
                </View>

                {highContrast ? (
                  <Text style={styles.helperText}>
                    Enquanto o alto contraste estiver ativo, ele substitui temporariamente as cores dos modos claro e escuro.
                  </Text>
                ) : null}
              </View>

              <View style={styles.card}>
                <View style={styles.settingRow}>
                  <View style={styles.sectionHeaderInline}>
                    <View style={styles.sectionIcon} accessible={false}>
                      <AlignLeft size={20} color={theme.accent} accessible={false} />
                    </View>
                    <View style={styles.sectionCopy}>
                      <Text style={styles.sectionTitle} accessibilityRole="header">Espaçamento de leitura ampliado</Text>
                      <Text style={styles.sectionDescription}>
                        Aumenta a entrelinha e o espaçamento entre caracteres para deixar blocos de texto mais fáceis de acompanhar.
                      </Text>
                    </View>
                  </View>

                  <Switch
                    value={readingSpacing}
                    onValueChange={setReadingSpacing}
                    trackColor={{ false: theme.borderColor, true: theme.accent }}
                    thumbColor={readingSpacing ? '#FFFFFF' : '#F4F4F4'}
                    ios_backgroundColor={theme.borderColor}
                    accessibilityRole="switch"
                    accessibilityLabel="Espaçamento de leitura ampliado"
                    accessibilityHint="Aumenta a entrelinha e o espaçamento entre caracteres"
                    accessibilityState={{ checked: readingSpacing }}
                  />
                </View>
                <Text style={styles.helperText}>
                  A opção é aplicada aos textos do sistema e também aos campos de texto compatíveis, sem alterar o conteúdo.
                </Text>
              </View>

              <View style={styles.card} accessible={false}>
                <View style={styles.sectionHeader}>
                  <View style={styles.sectionIcon} accessible={false}>
                    <Accessibility size={20} color={theme.accent} accessible={false} />
                  </View>
                  <View style={styles.sectionCopy}>
                    <Text style={styles.sectionTitle} accessibilityRole="header">Leitores de tela</Text>
                    <Text style={styles.sectionDescription}>
                      O Portal da Arte usa rótulos, funções e estados de acessibilidade nos controles globais para melhorar a navegação com TalkBack e VoiceOver.
                    </Text>
                    <Text
                      style={styles.screenReaderStatus}
                      accessibilityLiveRegion="polite"
                      accessibilityLabel={`Leitor de tela ${screenReaderEnabled ? 'detectado' : 'não detectado'}`}
                    >
                      {screenReaderEnabled ? 'Leitor de tela detectado neste dispositivo.' : 'Leitor de tela não detectado no momento.'}
                    </Text>
                  </View>
                </View>
              </View>

              <View style={styles.previewCard}>
                <Text style={styles.previewLabel}>Pré-visualização</Text>
                <Text style={styles.previewTitle}>Portal da Arte</Text>
                <Text style={styles.previewText}>
                  Este texto mostra como a leitura ficará com as preferências selecionadas. Uma leitura confortável deve continuar clara mesmo quando a fonte e os espaçamentos forem ampliados.
                </Text>
              </View>

              <TouchableOpacity
                style={styles.resetButton}
                onPress={resetAccessibility}
                activeOpacity={0.8}
                accessibilityRole="button"
                accessibilityLabel="Restaurar configurações de acessibilidade para o padrão"
                accessibilityHint="Restaura fonte para 100 por cento e desativa alto contraste e espaçamento ampliado"
              >
                <RotateCcw size={17} color={theme.textPrimary} accessible={false} />
                <Text style={styles.resetButtonText}>Restaurar padrão</Text>
              </TouchableOpacity>
                </>
              ) : null}
            </View>
          </ScrollView>
        </View>
      </View>
      <Modal
        visible={activeLocationPicker !== null}
        transparent
        animationType="fade"
        onRequestClose={() => setActiveLocationPicker(null)}
      >
        <View style={styles.locationModalOverlay}>
          <TouchableOpacity
            style={StyleSheet.absoluteFillObject}
            activeOpacity={1}
            onPress={() => setActiveLocationPicker(null)}
            accessibilityRole="button"
            accessibilityLabel="Fechar seleção de localização"
          />
          <View style={styles.locationModalContent}>
            <View style={styles.locationModalHeader}>
              <Text style={styles.locationModalTitle}>
                {activeLocationPicker === 'state' ? 'Selecione o estado (UF)' : 'Selecione a cidade'}
              </Text>
              <TouchableOpacity
                style={styles.locationModalClose}
                onPress={() => setActiveLocationPicker(null)}
                accessibilityRole="button"
                accessibilityLabel="Fechar"
              >
                <X size={18} color={theme.textSecondary} accessible={false} />
              </TouchableOpacity>
            </View>

            {(activeLocationPicker === 'state' && loadingStates) || (activeLocationPicker === 'city' && loadingCities) ? (
              <View style={styles.locationModalLoading}>
                <ActivityIndicator size="large" color={theme.accent} />
                <Text style={styles.locationModalMessage}>Carregando opções do IBGE...</Text>
              </View>
            ) : activeLocationPicker === 'state' && statesError ? (
              <Text style={styles.locationModalMessage}>{statesError}</Text>
            ) : activeLocationPicker === 'city' && citiesError ? (
              <Text style={styles.locationModalMessage}>{citiesError}</Text>
            ) : (
              <FlatList
                data={activeLocationPicker === 'state' ? ibgeStates : ibgeCities}
                keyExtractor={(item) => item}
                style={styles.locationModalList}
                showsVerticalScrollIndicator={false}
                ListEmptyComponent={<Text style={styles.locationModalMessage}>Nenhuma opção encontrada.</Text>}
                renderItem={({ item }) => (
                  <TouchableOpacity
                    style={styles.locationModalOption}
                    onPress={() => selectLocationOption(item)}
                    activeOpacity={0.75}
                    accessibilityRole="button"
                  >
                    <Text style={styles.locationModalOptionText}>{item}</Text>
                  </TouchableOpacity>
                )}
              />
            )}
          </View>
        </View>
      </Modal>
    </SafeAreaView>
  );
}

const getStyles = (theme: any, compact: boolean) =>
  StyleSheet.create({
    container: {
      flex: 1,
      backgroundColor: theme.mainBg,
      ...Platform.select({ web: compact ? { minHeight: '100dvh' as any } : { height: '100vh' as any, overflow: 'hidden' } }),
    },
    dashboardContainer: { flex: 1, flexDirection: 'row', backgroundColor: theme.mainBg },
    mainContent: { flex: 1, minWidth: 0, backgroundColor: theme.mainBg },
    scrollView: { flex: 1 },
    scrollContent: { flexGrow: 1, paddingBottom: 36 },
    contentWrapper: {
      width: '100%', maxWidth: 960, alignSelf: 'center',
      paddingHorizontal: compact ? 18 : 32, paddingTop: compact ? 22 : 32,
    },
    settingsHero: {
      backgroundColor: theme.heroBg || theme.textPrimary,
      borderRadius: 26,
      padding: compact ? 20 : 28,
      marginBottom: 22,
      overflow: 'hidden',
      position: 'relative',
      ...Platform.select({ web: { boxShadow: `0 18px 42px ${theme.shadowStrong || theme.shadowColor}` } }),
    },
    settingsHeroOrb: {
      position: 'absolute', width: 180, height: 180, borderRadius: 90, right: -55, top: -75,
      backgroundColor: theme.accent, opacity: 0.16,
    },
    settingsHeroEyebrowRow: { flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 10 },
    settingsHeroEyebrow: { color: theme.artGold || theme.accent, fontSize: 9, fontWeight: '900', letterSpacing: 1.5 },
    settingsHeroTitle: { color: theme.heroText || '#FFFFFF', fontFamily: 'serif', fontSize: compact ? 27 : 31, lineHeight: compact ? 32 : 37, fontWeight: '900', letterSpacing: -0.6, maxWidth: 670 },
    settingsHeroText: { color: theme.heroMuted || '#E6D8CF', fontSize: 12.5, lineHeight: 19, marginTop: 10, maxWidth: 620 },
    tabs: { alignSelf: 'flex-start', maxWidth: '100%', flexWrap: 'wrap', flexDirection: 'row', backgroundColor: theme.surfaceMuted || theme.cardBg, borderWidth: 1, borderColor: theme.borderColor, borderRadius: 16, padding: 5, marginBottom: 22 },
    activeTab: { minHeight: 42, flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: 14, paddingVertical: 8, borderRadius: 12, backgroundColor: theme.cardBg, borderWidth: 1, borderColor: theme.borderColor, ...Platform.select({ web: { boxShadow: `0 6px 16px ${theme.shadowColor}` } }) },
    activeTabText: { color: theme.accent, fontSize: 14, fontWeight: '700' },
    card: { backgroundColor: theme.cardBg, borderWidth: 1, borderColor: theme.borderColor, borderLeftWidth: 4, borderLeftColor: theme.accent, borderRadius: 20, padding: compact ? 18 : 22, marginBottom: 16, ...Platform.select({ web: { boxShadow: `0 10px 28px ${theme.shadowColor || 'rgba(0,0,0,0.05)'}` } }) },
    sectionHeader: { flexDirection: 'row', alignItems: 'flex-start', gap: 12, marginBottom: 4 },
    sectionHeaderNoMargin: { flex: 1, minWidth: 0, marginBottom: 0 },
    accountSectionHeading: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10, marginBottom: 4 },
    editActionButton: { minHeight: 38, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6, borderWidth: 1, borderColor: theme.accent, borderRadius: 11, paddingHorizontal: 12, paddingVertical: 8, backgroundColor: theme.accentSoft || theme.menuActiveBg },
    editActionText: { color: theme.accent, fontSize: 12, fontWeight: '800' },
    detailsGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 10, marginTop: 18 },
    detailItem: { flexBasis: compact ? '100%' : '47%', flexGrow: 1, minWidth: compact ? '100%' : 180, borderWidth: 1, borderColor: theme.borderColor, borderRadius: 12, backgroundColor: theme.surfaceMuted || theme.cardBg, paddingHorizontal: 14, paddingVertical: 12 },
    detailLabel: { color: theme.textSecondary, fontSize: 10, fontWeight: '800', letterSpacing: 0.5, textTransform: 'uppercase', marginBottom: 6 },
    detailValue: { color: theme.textPrimary, fontSize: 13, fontWeight: '700', lineHeight: 19 },
    editActionsRow: { flexDirection: compact ? 'column' : 'row', alignItems: compact ? 'stretch' : 'center', gap: 10, marginTop: 2 },
    cancelActionButton: { minHeight: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 7, borderWidth: 1, borderColor: theme.borderColor, borderRadius: 12, paddingHorizontal: 14, paddingVertical: 10, backgroundColor: theme.surfaceMuted || theme.cardBg, marginTop: 20 },
    cancelActionText: { color: theme.textSecondary, fontSize: 12, fontWeight: '700' },
    sectionHeaderInline: { flex: 1, minWidth: 0, flexDirection: 'row', alignItems: 'flex-start', gap: 12, paddingRight: 16 },
    sectionIcon: { width: 40, height: 40, borderRadius: 11, alignItems: 'center', justifyContent: 'center', backgroundColor: theme.accentSoft || theme.menuActiveBg, borderWidth: 1, borderColor: theme.borderColor },
    sectionCopy: { flex: 1, minWidth: 0 },
    sectionTitle: { color: theme.textPrimary, fontSize: 16, fontWeight: '700' },
    sectionDescription: { color: theme.textSecondary, fontSize: 12, lineHeight: 18, marginTop: 4 },
    settingRow: { flexDirection: compact ? 'column' : 'row', alignItems: compact ? 'flex-start' : 'center', justifyContent: 'space-between', gap: compact ? 14 : 18 },
    fontOptions: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
    fontOption: { minWidth: 76, height: 44, borderRadius: 11, borderWidth: 1, borderColor: theme.borderColor, backgroundColor: theme.cardBg, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 12 },
    fontOptionSelected: { borderColor: theme.accent, backgroundColor: theme.menuActiveBg, borderWidth: 2 },
    fontOptionText: { color: theme.textPrimary, fontSize: 13, fontWeight: '600' },
    fontOptionTextSelected: { color: theme.accent, fontWeight: '800' },
    helperText: { color: theme.textSecondary, fontSize: 11, lineHeight: 17, marginTop: 14 },
    screenReaderStatus: { color: theme.textPrimary, fontSize: 12, fontWeight: '700', marginTop: 10 },
    previewCard: { backgroundColor: theme.surfaceMuted || theme.cardBg, borderWidth: 1, borderColor: theme.borderColor, borderRadius: 22, padding: compact ? 18 : 24, marginBottom: 16 },
    previewLabel: { color: theme.textSecondary, fontSize: 11, fontWeight: '700', textTransform: 'uppercase', marginBottom: 8 },
    previewTitle: { color: theme.textPrimary, fontSize: 20, fontWeight: '800', marginBottom: 6 },
    previewText: { color: theme.textSecondary, fontSize: 13, lineHeight: 20 },
    resetButton: { minHeight: 44, alignSelf: 'flex-start', flexDirection: 'row', alignItems: 'center', gap: 8, borderWidth: 1, borderColor: theme.borderColor, borderRadius: 12, paddingVertical: 10, paddingHorizontal: 14, backgroundColor: theme.cardBg },
    resetButtonText: { color: theme.textPrimary, fontSize: 12, fontWeight: '700' },
    tabButton: { minHeight: 42, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, paddingHorizontal: 14, paddingVertical: 8, borderRadius: 12, borderWidth: 1, borderColor: 'transparent' },
    tabButtonActive: { backgroundColor: theme.cardBg, borderColor: theme.borderColor, ...Platform.select({ web: { boxShadow: `0 6px 16px ${theme.shadowColor}` } }) },
    tabButtonText: { color: theme.textSecondary, fontSize: 13, fontWeight: '600' },
    tabButtonTextActive: { color: theme.accent, fontWeight: '800' },
    notice: { borderRadius: 13, paddingHorizontal: 15, paddingVertical: 12, marginBottom: 16, borderWidth: 1 },
    noticeSuccess: { backgroundColor: theme.successSoft || '#EAF6EE', borderColor: theme.success || '#8BC9A0' },
    noticeError: { backgroundColor: theme.dangerSoft || '#FFF0EF', borderColor: theme.danger || '#E7A29B' },
    noticeText: { color: theme.textPrimary, fontSize: 12, lineHeight: 18, fontWeight: '600' },
    loadingCard: { minHeight: 180, alignItems: 'center', justifyContent: 'center', gap: 12, backgroundColor: theme.cardBg, borderWidth: 1, borderColor: theme.borderColor, borderRadius: 20, padding: 24 },
    formField: { marginTop: 18, minWidth: 0 },
    fieldGrid: { flexDirection: compact ? 'column' : 'row', gap: compact ? 0 : 14 },
    fieldColumn: { flex: 1 },
    stateField: { maxWidth: compact ? '100%' : 180 },
    fieldLabel: { color: theme.textPrimary, fontSize: 12, fontWeight: '700', marginBottom: 8 },
    fieldInput: { minHeight: 48, borderWidth: 1, borderColor: theme.borderColor, borderRadius: 12, backgroundColor: theme.inputBg || theme.surfaceMuted || theme.cardBg, color: theme.textPrimary, fontSize: 13, paddingHorizontal: 14, paddingVertical: 11 },
    inputWithIcon: { minHeight: 48, flexDirection: 'row', alignItems: 'center', gap: 9, borderWidth: 1, borderColor: theme.borderColor, borderRadius: 12, backgroundColor: theme.inputBg || theme.surfaceMuted || theme.cardBg, paddingHorizontal: 12 },
    locationSelect: { minHeight: 48, flexDirection: 'row', alignItems: 'center', gap: 9, borderWidth: 1, borderColor: theme.borderColor, borderRadius: 12, backgroundColor: theme.inputBg || theme.surfaceMuted || theme.cardBg, paddingHorizontal: 12 },
    locationSelectDisabled: { opacity: 0.6 },
    locationSelectText: { flex: 1, minWidth: 0, color: theme.textPrimary, fontSize: 13, paddingVertical: 11 },
    locationSelectPlaceholder: { color: theme.textSecondary, fontWeight: '400' },
    locationModalOverlay: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 20, backgroundColor: theme.overlay || 'rgba(0,0,0,0.5)' },
    locationModalContent: { width: '100%', maxWidth: 420, maxHeight: '80%', borderWidth: 1, borderColor: theme.borderColor, borderRadius: 22, padding: 20, backgroundColor: theme.cardBg, ...Platform.select({ web: { boxShadow: `0 12px 36px ${theme.shadowStrong || theme.shadowColor}` } }) },
    locationModalHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginBottom: 12 },
    locationModalTitle: { flex: 1, color: theme.textPrimary, fontSize: 16, fontWeight: '800' },
    locationModalClose: { width: 34, height: 34, borderRadius: 10, alignItems: 'center', justifyContent: 'center', backgroundColor: theme.surfaceMuted || theme.cardBg },
    locationModalLoading: { minHeight: 150, alignItems: 'center', justifyContent: 'center', gap: 12 },
    locationModalMessage: { color: theme.textSecondary, fontSize: 12, lineHeight: 18, textAlign: 'center', paddingVertical: 20 },
    locationModalList: { maxHeight: 420 },
    locationModalOption: { minHeight: 44, justifyContent: 'center', paddingVertical: 11, borderBottomWidth: 1, borderBottomColor: theme.borderColor },
    locationModalOptionText: { color: theme.textPrimary, fontSize: 13, fontWeight: '600' },
    fieldInputInline: { flex: 1, minWidth: 0, color: theme.textPrimary, fontSize: 13, paddingVertical: 11 },
    documentTypeRow: { flexDirection: 'row', gap: 8, marginBottom: 9 },
    documentTypeButton: { minWidth: 74, minHeight: 34, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 12, borderRadius: 9, borderWidth: 1, borderColor: theme.borderColor, backgroundColor: theme.surfaceMuted || theme.cardBg },
    documentTypeButtonActive: { borderColor: theme.accent, backgroundColor: theme.menuActiveBg },
    documentTypeText: { color: theme.textSecondary, fontSize: 11, fontWeight: '700' },
    documentTypeTextActive: { color: theme.accent, fontWeight: '900' },
    currentEmailBox: { borderWidth: 1, borderColor: theme.borderColor, borderRadius: 12, paddingHorizontal: 14, paddingVertical: 12, marginTop: 16, backgroundColor: theme.surfaceMuted || theme.cardBg },
    currentEmailText: { color: theme.textPrimary, fontSize: 13, fontWeight: '700' },
    passwordInputRow: { minHeight: 48, flexDirection: 'row', alignItems: 'center', borderWidth: 1, borderColor: theme.borderColor, borderRadius: 12, backgroundColor: theme.inputBg || theme.surfaceMuted || theme.cardBg, paddingLeft: 14, paddingRight: 8 },
    passwordFieldInput: { flex: 1, minWidth: 0, color: theme.textPrimary, fontSize: 13, paddingVertical: 11 },
    passwordVisibilityButton: { width: 36, height: 36, borderRadius: 9, alignItems: 'center', justifyContent: 'center' },
    primaryButton: { minHeight: 46, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 9, borderRadius: 12, backgroundColor: theme.accent, paddingHorizontal: 16, paddingVertical: 11, marginTop: 20, alignSelf: 'flex-start' },
    primaryButtonText: { color: '#FFFFFF', fontSize: 12, fontWeight: '800' },
    buttonDisabled: { opacity: 0.65 },
    securityHint: { flexDirection: 'row', alignItems: 'flex-start', gap: 9, padding: 12, marginTop: 16, borderRadius: 11, backgroundColor: theme.surfaceMuted || theme.cardBg, borderWidth: 1, borderColor: theme.borderColor },
    securityHintText: { flex: 1, color: theme.textSecondary, fontSize: 11, lineHeight: 16 },
  });
